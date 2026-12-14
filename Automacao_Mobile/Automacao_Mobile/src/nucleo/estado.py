"""
Estado do app (grupos, filtros, seleção, abas, preferências), sem dependência da interface.
Portado das regras do MainWindow do programa do computador.
"""
from config import RATE_LIMIT_DELAY
from nucleo.formatacao import chave_ordenacao_texto, calcular_tempo_estimado
from utils import preferencias
from utils.group_manager import GroupManager

TIPOS = ["Todos", "Administrativo", "Estratégia", "Pedagógico", "Redação e Português"]
MODALIDADES = ["Todos", "AE", "AR", "AE + AR"]
ORDENACOES = ["Mensagem mais recente", "Mensagem mais antiga", "Aluno (A-Z)", "Aluno (Z-A)"]

ABA_TODOS = 0
ABA_MARCADOS = 1
ABA_NAO_MARCADOS = 2

ORDEM_RECENTE = 0
ORDEM_ANTIGA = 1
ORDEM_ALUNO = 2
ORDEM_ALUNO_DESC = 3


class Estado:
    def __init__(self):
        self.prefs = preferencias.carregar()
        self.modelos = preferencias.carregar_modelos()

        self.todos_grupos = []
        self.grupos_filtrados = []
        # grupos marcados (independe de filtro e de aba); restaurados se "lembrar" estiver ligado
        self.ids_selecionados = (set(self.prefs["grupos_selecionados"])
                                 if self.prefs["manter_grupos_selecionados"] else set())

        self.filtro_tipo = "Todos"
        self.filtro_modalidade = "Todos"
        self.filtro_ano = "Todos"
        self.filtro_nome = ""
        self.ordenacao = ORDEM_RECENTE
        self.aba = ABA_TODOS
        self.anos = []
        self.ano_pendente = None  # ano salvo, aplicado quando os anos carregarem

        self.imagens = []  # caminhos das imagens anexadas

        # Disparo
        self.falhas_ultimo = []         # grupos que falharam no último disparo (para reenviar)
        self.params_ultimo = None       # mensagem/datas/imagens do último disparo
        self.modo_reenvio = False

        self.restaurar_filtros()

    # ------------------------------------------------------------------ preferências

    @property
    def manter(self):
        return self.prefs["manter_grupos_selecionados"]

    def restaurar_filtros(self):
        """Aplica os filtros salvos (se a opção "lembrar" estiver ligada)"""
        filtros = self.prefs.get("filtros") or {}
        if not self.manter or not filtros:
            return

        if filtros.get("tipo") in TIPOS:
            self.filtro_tipo = filtros["tipo"]
        if filtros.get("modalidade") in MODALIDADES:
            self.filtro_modalidade = filtros["modalidade"]
        self.filtro_nome = str(filtros.get("nome", ""))

        ordenacao = filtros.get("ordenacao")
        if isinstance(ordenacao, int) and 0 <= ordenacao < len(ORDENACOES):
            self.ordenacao = ordenacao

        # Os anos só existem depois que os grupos carregam: o ano fica pendente até lá
        ano = filtros.get("ano")
        self.ano_pendente = ano if isinstance(ano, str) and ano != "Todos" else None

    def coletar_filtros(self):
        """Estado atual dos filtros e da ordenação"""
        # Se os anos ainda não carregaram, mantém o ano salvo em vez de sobrescrevê-lo com "Todos"
        ano = self.ano_pendente if self.ano_pendente is not None else self.filtro_ano
        return {
            "tipo": self.filtro_tipo,
            "modalidade": self.filtro_modalidade,
            "ano": ano,
            "nome": self.filtro_nome,
            "ordenacao": self.ordenacao,
        }

    def salvar_preferencias(self, rascunho):
        """Grava as preferências. Retorna texto de erro ou None."""
        manter = self.manter
        self.prefs["grupos_selecionados"] = sorted(self.ids_selecionados) if manter else []
        self.prefs["filtros"] = self.coletar_filtros() if manter else {}
        self.prefs["rascunho_mensagem"] = rascunho  # sempre lembrado
        try:
            preferencias.salvar(self.prefs)
        except OSError as e:
            return str(e)
        return None

    # ------------------------------------------------------------------ grupos e filtros

    def receber_grupos(self, grupos):
        """Guarda os grupos carregados, prepara os anos e refaz o filtro"""
        self.todos_grupos = grupos

        # Descarta ids salvos de grupos que não existem mais (saiu do grupo, foi renomeado/excluído)
        self.ids_selecionados &= {g['id'] for g in grupos}

        ano_atual = self.filtro_ano
        if self.ano_pendente is not None:  # ano salvo da sessão anterior, ainda não aplicado
            ano_atual = self.ano_pendente
            self.ano_pendente = None
        self.anos = GroupManager.extrair_anos(grupos)
        self.filtro_ano = ano_atual if ano_atual in self.anos else "Todos"

        self.aplicar_filtros()

    def aplicar_filtros(self):
        """Refaz grupos_filtrados. A seleção fica em ids_selecionados, então os filtros nunca a perdem."""
        nome = self.filtro_nome.strip()
        self.grupos_filtrados = GroupManager.filtrar_grupos(
            self.todos_grupos,
            self.filtro_tipo if self.filtro_tipo != "Todos" else None,
            self.filtro_modalidade if self.filtro_modalidade != "Todos" else None,
            nome if nome else None,
            self.filtro_ano if self.filtro_ano != "Todos" else None,
        )

    def ordenar_grupos(self, grupos):
        """Ordena conforme a escolha. Grupos sem data de mensagem (ou sem aluno) ficam no fim."""
        modo = self.ordenacao

        if modo in (ORDEM_ALUNO, ORDEM_ALUNO_DESC):
            com_aluno = [g for g in grupos if g.get('nome_aluno')]
            sem_aluno = [g for g in grupos if not g.get('nome_aluno')]
            com_aluno.sort(
                key=lambda g: (chave_ordenacao_texto(g['nome_aluno']), chave_ordenacao_texto(g['nome'])),
                reverse=(modo == ORDEM_ALUNO_DESC)
            )
            sem_aluno.sort(key=lambda g: chave_ordenacao_texto(g['nome']))
            return com_aluno + sem_aluno

        com_data = [g for g in grupos if g.get('ultima_msg_ts')]
        sem_data = [g for g in grupos if not g.get('ultima_msg_ts')]
        com_data.sort(key=lambda g: g['ultima_msg_ts'], reverse=(modo == ORDEM_RECENTE))
        return com_data + sem_data

    def grupos_da_aba_atual(self):
        """Grupos que a aba selecionada deve mostrar (já ordenados)"""
        if self.aba == ABA_MARCADOS:
            # Todos os marcados, mesmo os que estão fora do filtro atual
            grupos = [g for g in self.todos_grupos if g['id'] in self.ids_selecionados]
        elif self.aba == ABA_NAO_MARCADOS:
            grupos = [g for g in self.grupos_filtrados if g['id'] not in self.ids_selecionados]
        else:
            grupos = self.grupos_filtrados
        return self.ordenar_grupos(grupos)

    def titulos_abas(self):
        """Textos das três abas, com a quantidade de grupos em cada uma"""
        nao_marcados = sum(1 for g in self.grupos_filtrados if g['id'] not in self.ids_selecionados)
        return [
            f"Todos ({len(self.grupos_filtrados)})",
            f"Marcados ({len(self.ids_selecionados)})",
            f"Não marcados ({nao_marcados})",
        ]

    def texto_lista_vazia(self):
        return {
            ABA_TODOS: "Nenhum grupo encontrado com esses filtros",
            ABA_MARCADOS: "Nenhum grupo marcado ainda",
            ABA_NAO_MARCADOS: "Não há grupos desmarcados com esses filtros",
        }[self.aba]

    def grupo_passa_filtro_atual(self, grupo):
        """Verifica se um grupo passa nos filtros atuais"""
        nome = self.filtro_nome.strip().lower()
        if self.filtro_tipo != "Todos" and grupo['tipo'] != self.filtro_tipo:
            return False
        if not GroupManager.passa_modalidade(grupo, self.filtro_modalidade):
            return False
        if not GroupManager.passa_ano(grupo, self.filtro_ano):
            return False
        if nome and nome not in grupo['nome'].lower():
            return False
        return True

    def texto_contagem(self):
        total = len(self.todos_grupos)
        filtrados = len(self.grupos_filtrados)
        if filtrados == total:
            return f"📊 {total} grupos disponíveis"
        return f"📊 Mostrando {filtrados} de {total} grupos"

    # ------------------------------------------------------------------ seleção

    def alternar_grupo(self, grupo_id, marcado):
        if marcado:
            self.ids_selecionados.add(grupo_id)
        else:
            self.ids_selecionados.discard(grupo_id)

    def alternar_grupos_visiveis(self, marcar):
        """Marca/desmarca os grupos exibidos na aba atual. Retorna quantos mudaram."""
        alterados = 0
        for g in self.grupos_da_aba_atual():
            if (g['id'] in self.ids_selecionados) != marcar:
                self.alternar_grupo(g['id'], marcar)
                alterados += 1
        return alterados

    def obter_grupos_selecionados(self):
        """Grupos selecionados, na ordem original"""
        return [g for g in self.todos_grupos if g['id'] in self.ids_selecionados]

    def resumo_selecao(self):
        """(texto, ok): ok=False quando não há grupo selecionado"""
        num = len(self.ids_selecionados & {g['id'] for g in self.todos_grupos})
        if num == 0:
            return "❌ Nenhum grupo selecionado", False
        tempo = calcular_tempo_estimado(num, RATE_LIMIT_DELAY)
        return f"✓ {num} grupo(s) selecionado(s) • Tempo estimado: {tempo}", True

    # ------------------------------------------------------------------ modelos

    def salvar_modelo(self, nome, texto):
        """Guarda (ou substitui) um modelo. Retorna o nome gravado. Pode lançar OSError."""
        existente = self.modelo_por_nome(nome)
        if existente:
            existente["texto"] = texto
            nome = existente["nome"]
        else:
            self.modelos.append({"nome": nome, "texto": texto})
            self.modelos.sort(key=lambda m: chave_ordenacao_texto(m["nome"]))
        preferencias.salvar_modelos(self.modelos)
        return nome

    def modelo_por_nome(self, nome):
        return next((m for m in self.modelos if m["nome"].casefold() == nome.casefold()), None)

    def excluir_modelo(self, modelo):
        self.modelos.remove(modelo)
        preferencias.salvar_modelos(self.modelos)

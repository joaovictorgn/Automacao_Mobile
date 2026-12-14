"""
Tela principal do app de celular.

Duas disposições com os MESMOS controles e funções do programa do computador:
  - paisagem: igual ao computador (grupos à esquerda, mensagem e disparo à direita, 2:3)
  - retrato:  três abas na parte de baixo (Grupos, Mensagem, Disparo)

Tudo que o usuário vê é recriado a partir do estado quando o celular gira, então girar a tela
no meio de um disparo não interrompe nada: o disparo roda no núcleo, fora dos controles.
"""
import asyncio
import os
from datetime import datetime, time, timedelta, timezone

import flet as ft

import tema as T
from config import RATE_LIMIT_DELAY
from nucleo import agendamento, registro, servico
from nucleo.estado import (ABA_MARCADOS, ABA_NAO_MARCADOS, ABA_TODOS, MODALIDADES, ORDENACOES,
                           TIPOS)
from nucleo.formatacao import (aplicar_formatacao, calcular_tempo_estimado,
                               chave_ordenacao_texto, telegram_para_segmentos)
from ui import componentes as C
from utils import preferencias
from utils.group_manager import GroupManager

FORMATOS_TEXTO = [  # (letra, dica, marcador)
    ("B", "Negrito", "**"),
    ("I", "Itálico", "__"),
    ("S", "Tachado", "~~"),
    ("M", "Monoespaçado", "```"),
]

PLACEHOLDER_MENSAGEM = ("Digite sua mensagem aqui...\n\nExemplo:\n"
                        "Olá {nome}! Lembrete importante sobre sua atividade...")


class PrincipalTela:
    def __init__(self, app):
        self.app = app
        self.page = app.page
        self.srv = app.srv
        self.estado = app.estado

        # --- estado da tela (sobrevive à rotação: os controles são refeitos a partir daqui)
        self.texto_msg = self.estado.prefs["rascunho_mensagem"]
        self.sel = (-1, -1)                 # seleção atual da caixa de mensagem
        self.modelo_sel = "-1"              # modelo escolhido na lista ("-1" = nenhum)
        self.modo = "agora"                 # "agora" ou "agendar"
        inicio = agendamento.agora_local() + timedelta(hours=1)
        self.ag_data = inicio.date()
        self.ag_hora = time(inicio.hour, inicio.minute)
        self.ag_final = self.ag_data + timedelta(days=28)
        self.repetir = False
        self.dias = "7"
        self.preview = ("vazio", "")        # ("vazio"|"aviso"|"ok", ...)
        self.prog_texto = "Aguardando..."
        self.prog_valor = 0.0
        self.ocupado = None                 # None | "disparo" | "apagar" | "editar"
        self.pausado = False
        self.teste_ocupado = False
        self.carregando = True
        self.erro_grupos = ""
        self.usuario = "👤 Usuário conectado"
        self.aba_retrato = 0
        self.paisagem = None
        self.logs = []

        self.disparo = None
        self._ultimo_em_apagamento = None
        self._edicao = None
        self._versao_salvar = 0
        self._versao_filtro = 0
        self._picker = None
        self._visiveis = 0

    # =========================================================================
    # MONTAGEM
    # =========================================================================

    def eh_paisagem(self):
        """Paisagem de verdade. O teclado na tela diminui a altura, então um celular em retrato
        (largura pequena) nunca é tratado como paisagem só porque o teclado abriu."""
        largura = self.page.width or 0
        altura = self.page.height or 0
        return altura > 0 and largura >= 560 and largura > altura * 1.1

    def mostrar(self):
        """(Re)monta a tela de acordo com a orientação atual"""
        self.paisagem = self.eh_paisagem()
        self._criar_controles()
        self.page.clean()
        self.page.add(self._layout())
        self._renderizar_lista()
        self._sincronizar()

    def _larg_dialogo(self):
        return max(240, min(440, (self.page.width or 400) - 90))

    # ------------------------------------------------------------------ controles

    def _criar_controles(self):
        e = self.estado

        # ----- barra superior
        self.lbl_usuario = ft.Text(self.usuario, size=13, color=T.TEXTO_2, max_lines=1,
                                   overflow=ft.TextOverflow.ELLIPSIS, expand=True)
        self.chk_lembrar = ft.Checkbox(label="Lembrar seleção e filtros", value=e.manter,
                                       on_change=self.ao_lembrar)
        self.mi_lembrar = ft.PopupMenuItem(content="Lembrar seleção e filtros", checked=e.manter,
                                           on_click=self.ao_lembrar_menu)

        # ----- grupos
        self.dd_tipo = C.dropdown("Tipo", [(t, t) for t in TIPOS], e.filtro_tipo, self.ao_tipo, expand=True)
        self.dd_modalidade = C.dropdown("Modalidade", [(m, m) for m in MODALIDADES], e.filtro_modalidade,
                                        self.ao_modalidade, expand=True)
        self.dd_ano = C.dropdown("Ano", self._opcoes_ano(), self._valor_ano(), self.ao_ano, expand=True)
        self.tf_nome = C.campo(dica="Digite para filtrar pelo nome...", valor=e.filtro_nome,
                               on_change=self.ao_nome, dense=True, text_size=13,
                               prefix_icon=ft.Icons.SEARCH)
        self.btn_recarregar = C.botao("🔄 Recarregar", self.carregar_grupos, altura=38)
        self.btn_sel_todos = C.botao("✓ Selecionar Todos", self.selecionar_todos, altura=38)
        self.btn_desm_todos = C.botao("✗ Desmarcar Todos", self.desmarcar_todos, altura=38)
        self.lbl_contagem = ft.Text("Carregando grupos...", size=13, color=T.TEXTO_2)
        self.dd_ordem = C.dropdown("Ordenar", [(str(i), t) for i, t in enumerate(ORDENACOES)],
                                   str(e.ordenacao), self.ao_ordenar)
        self.segmentos = [ft.Segment(value=str(i), label=ft.Text("", size=12)) for i in range(3)]
        self.seg_abas = ft.SegmentedButton(
            segments=self.segmentos, selected=[str(e.aba)], allow_empty_selection=False,
            show_selected_icon=False, on_change=self.ao_trocar_aba,
        )
        self.aviso_lista = ft.Container(
            visible=False, padding=ft.Padding.all(25), alignment=ft.Alignment.CENTER,
            content=ft.Text("", italic=True, color=T.TEXTO_APAGADO, text_align=ft.TextAlign.CENTER),
        )
        self.lista = ft.ListView(controls=[self.aviso_lista], expand=True, spacing=0)

        # ----- mensagem
        self.tf_msg = C.campo(
            valor=self.texto_msg, dica=PLACEHOLDER_MENSAGEM, multiline=True, min_lines=7, max_lines=14,
            on_change=self.ao_mudar_msg, on_selection_change=self.ao_mudar_selecao,
        )
        self.botoes_formato = []
        for letra, dica, marcador in FORMATOS_TEXTO:
            estilo = {
                "B": ft.TextStyle(weight=ft.FontWeight.BOLD),
                "I": ft.TextStyle(italic=True),
                "S": ft.TextStyle(decoration=ft.TextDecoration.LINE_THROUGH),
                "M": ft.TextStyle(font_family="monospace"),
            }[letra]
            self.botoes_formato.append(ft.FilledButton(
                content=ft.Text(letra, size=16, style=estilo), bgcolor=T.CARD_DESTAQUE, color=T.TEXTO,
                width=46, height=40, tooltip=dica,
                on_click=lambda ev, m=marcador: self.formatar(m),
                style=ft.ButtonStyle(padding=ft.Padding.all(0), shape=ft.RoundedRectangleBorder(radius=8)),
            ))
        self.dd_modelo = C.dropdown("Modelos", self._opcoes_modelo(), self.modelo_sel,
                                    self.ao_escolher_modelo, expand=True)
        self.btn_salvar_modelo = C.botao("💾 Salvar como modelo", self.salvar_modelo, altura=38)
        self.btn_excluir_modelo = C.botao("🗑 Excluir modelo", self.excluir_modelo, altura=38)
        self.btn_anexar = C.botao("📎 Anexar Imagem(ns)", self.anexar_imagens, altura=38)
        self.btn_limpar_img = C.botao("🗑 Limpar", self.limpar_imagens, altura=38)
        self.lbl_imagens = ft.Text("Nenhuma imagem anexada", size=12, color=T.TEXTO_APAGADO)

        # ----- preview
        self.txt_preview = ft.Text("Selecione um grupo para ver o preview", selectable=True, size=13)
        self.btn_preview = C.botao("Atualizar Preview", self.atualizar_preview, altura=38)
        self.btn_teste = C.botao("🧪 Enviar teste para mim", self.enviar_teste, altura=38)

        # ----- agendamento
        self.rg_modo = ft.RadioGroup(
            value=self.modo, on_change=self.ao_mudar_modo,
            content=ft.Column([
                ft.Radio(value="agora", label="Disparar imediatamente"),
                ft.Radio(value="agendar", label="Agendar para uma data/hora"),
            ], spacing=0),
        )
        self.btn_data = C.botao("", self.escolher_data, altura=38, icone=ft.Icons.CALENDAR_MONTH)
        self.btn_hora = C.botao("", self.escolher_hora, altura=38, icone=ft.Icons.ACCESS_TIME)
        self.chk_repetir = ft.Checkbox(label="Repetir a cada", value=self.repetir, on_change=self.ao_mudar_repetir)
        self.tf_dias = C.campo(valor=self.dias, width=70, dense=True, text_size=13,
                               keyboard_type=ft.KeyboardType.NUMBER, on_change=self.ao_mudar_dias)
        self.btn_final = C.botao("", self.escolher_data_final, altura=38, icone=ft.Icons.EVENT)
        self.lbl_repeticao = ft.Text("", size=12, color=T.TEXTO_2)
        self.box_repeticao = ft.Column([
            ft.Row([self.chk_repetir, self.tf_dias, ft.Text("dia(s)", size=13)], wrap=True,
                   vertical_alignment=ft.CrossAxisAlignment.CENTER),
            ft.Row([ft.Text("Até:", size=13), self.btn_final], vertical_alignment=ft.CrossAxisAlignment.CENTER),
            self.lbl_repeticao,
        ], spacing=4)
        self.box_agenda = ft.Column([
            ft.Row([ft.Text("Data/Hora:", size=13), self.btn_data, self.btn_hora], wrap=True,
                   vertical_alignment=ft.CrossAxisAlignment.CENTER),
            self.box_repeticao,
            C.texto_apagado("💡 O Telegram enviará no horário mesmo com o app fechado."),
        ], spacing=8, visible=self.modo == "agendar")

        # ----- botões de disparo
        self.btn_iniciar = C.botao("▶ Iniciar Disparo", self.iniciar_disparo, "pri", altura=46, expand=True)
        self.btn_pausar = C.botao("⏸ Pausar", self.pausar_disparo, altura=46, expand=True)
        self.btn_cancelar = C.botao("⏹ Cancelar", self.cancelar_disparo, "perigo", altura=46, expand=True)
        self.btn_reenviar = C.botao("🔁 Reenviar para os que falharam", self.reenviar_falhas, "pri",
                                    altura=42, visible=False)
        self.btn_editar = C.botao("✏️ Editar último disparo", self.editar_ultimo_disparo, altura=42, expand=True)
        self.btn_apagar = C.botao("🗑 Apagar último disparo", self.apagar_ultimo_disparo, "perigo",
                                  altura=42, expand=True)
        self.lbl_ultimo = ft.Text("", size=12, color=T.TEXTO_APAGADO)

        # ----- status
        self.lbl_resumo = ft.Text("Nenhum grupo selecionado", size=13, weight=ft.FontWeight.BOLD)
        self.lbl_prog = ft.Text(self.prog_texto, size=13, color=T.TEXTO_2)
        self.barra = ft.ProgressBar(value=self.prog_valor, color=T.AMARELO, bgcolor=T.CARD_DESTAQUE,
                                    bar_height=8, border_radius=ft.BorderRadius.all(4))

    # ------------------------------------------------------------------ layout

    def _barra_superior(self):
        itens = [ft.PopupMenuItem(content="Fuso horário...", icon=ft.Icons.SCHEDULE,
                                  on_click=self.configurar_fuso)]
        linha = [self.lbl_usuario]
        if self.paisagem:
            linha += [self.chk_lembrar, C.botao("🚪 Sair", self.confirmar_logout, "perigo", altura=36)]
        else:
            itens = [self.mi_lembrar] + itens + [
                ft.PopupMenuItem(content="🚪 Sair", on_click=self.confirmar_logout)]
        linha.append(ft.PopupMenuButton(icon=ft.Icons.MORE_VERT, items=itens, icon_color=T.TEXTO_2))
        return ft.Container(
            padding=ft.Padding.symmetric(horizontal=12, vertical=4), bgcolor=T.CARD,
            border=ft.Border.only(bottom=ft.BorderSide(1, T.BORDA)),
            content=ft.Row(linha, spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER),
        )

    def _painel_grupos(self):
        return ft.Column([
            C.titulo("Selecione os Grupos"),
            C.cartao(ft.Column([
                ft.Row([self.dd_tipo, self.dd_modalidade, self.dd_ano], spacing=8),
                self.tf_nome,
            ], spacing=10), padding=10),
            ft.Row([self.btn_recarregar, self.btn_sel_todos, self.btn_desm_todos],
                   spacing=8, run_spacing=8, wrap=True),
            self.lbl_contagem,
            self.dd_ordem,
            ft.Row([self.seg_abas], scroll=ft.ScrollMode.AUTO),
            ft.Container(
                content=self.lista, expand=True, bgcolor=T.CARD, border=ft.Border.all(1, T.BORDA),
                border_radius=ft.BorderRadius.all(10), clip_behavior=ft.ClipBehavior.HARD_EDGE,
            ),
        ], spacing=10, expand=True)

    def _painel_mensagem(self):
        dica = ft.Container(
            content=ft.Text("💡 Use {nome} ou {aluno} para personalizar com o nome do aluno",
                            size=12, color=T.AMARELO_FORTE),
            padding=ft.Padding.symmetric(horizontal=10, vertical=6), bgcolor=T.AMARELO_SUAVE,
            border=ft.Border.all(1, T.STATUS_EM_PROGRESSO), border_radius=ft.BorderRadius.all(8),
        )
        return ft.Column([
            ft.Row([C.titulo("Mensagem"), ft.Row(self.botoes_formato, spacing=4)],
                   alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                   vertical_alignment=ft.CrossAxisAlignment.CENTER),
            dica,
            ft.Row([self.dd_modelo]),
            ft.Row([self.btn_salvar_modelo, self.btn_excluir_modelo], spacing=8, run_spacing=8, wrap=True),
            self.tf_msg,
            ft.Row([self.btn_anexar, self.btn_limpar_img], spacing=8, run_spacing=8, wrap=True),
            self.lbl_imagens,
        ], spacing=10)

    def _cartao_preview(self):
        return C.cartao(ft.Column([
            C.titulo("Preview da Personalização", 22),
            ft.Container(content=self.txt_preview, padding=ft.Padding.all(10), bgcolor=T.FUNDO,
                         border_radius=ft.BorderRadius.all(8), border=ft.Border.all(1, T.BORDA)),
            ft.Row([self.btn_preview, self.btn_teste], spacing=8, run_spacing=8, wrap=True),
        ], spacing=10))

    def _cartao_agenda(self):
        return C.cartao(ft.Column([self.rg_modo, self.box_agenda], spacing=8))

    def _botoes_disparo(self):
        return ft.Column([
            ft.Row([self.btn_iniciar, self.btn_pausar, self.btn_cancelar], spacing=8),
            ft.Row([self.btn_reenviar]),
            ft.Row([self.btn_editar, self.btn_apagar], spacing=8),
            self.lbl_ultimo,
        ], spacing=8)

    def _faixa_status(self):
        return ft.Container(
            padding=ft.Padding.symmetric(horizontal=14, vertical=8), bgcolor=T.CARD,
            border=ft.Border.only(top=ft.BorderSide(1, T.BORDA)),
            content=ft.Column([self.lbl_resumo, self.lbl_prog, self.barra], spacing=4, tight=True),
        )

    def _layout(self):
        if self.paisagem:
            # Igual ao computador: grupos (2) | mensagem e disparo (3)
            direita = ft.Column([
                self._painel_mensagem(),
                ft.Row([
                    ft.Container(self._cartao_preview(), expand=1),
                    ft.Container(ft.Column([self._cartao_agenda(), self._botoes_disparo()], spacing=10),
                                 expand=1),
                ], vertical_alignment=ft.CrossAxisAlignment.START, spacing=10),
                self._faixa_status_cartao(),
            ], spacing=12, scroll=ft.ScrollMode.AUTO, expand=True)
            corpo = ft.Row([
                ft.Container(self._painel_grupos(), expand=2, padding=ft.Padding.all(12)),
                ft.Container(direita, expand=3, padding=ft.Padding.all(12)),
            ], expand=True, vertical_alignment=ft.CrossAxisAlignment.START)
            return ft.SafeArea(expand=True, content=ft.Column([self._barra_superior(), corpo], expand=True,
                                                              spacing=0))

        # Retrato: três abas na parte de baixo
        conteudos = [
            ft.Container(self._painel_grupos(), expand=True, padding=ft.Padding.all(12)),
            ft.Column([self._painel_mensagem(), self._cartao_preview()], spacing=12,
                      scroll=ft.ScrollMode.AUTO, expand=True),
            ft.Column([self._cartao_agenda(), self._botoes_disparo()], spacing=12,
                      scroll=ft.ScrollMode.AUTO, expand=True),
        ]
        for i in (1, 2):
            conteudos[i] = ft.Container(conteudos[i], expand=True, padding=ft.Padding.all(12))
        self.nav = ft.NavigationBar(
            selected_index=self.aba_retrato, on_change=self.ao_trocar_aba_retrato, bgcolor=T.CARD,
            indicator_color=T.AMARELO_SUAVE,
            destinations=[
                ft.NavigationBarDestination(icon=ft.Icons.GROUP, label="Grupos"),
                ft.NavigationBarDestination(icon=ft.Icons.MESSAGE, label="Mensagem"),
                ft.NavigationBarDestination(icon=ft.Icons.ROCKET_LAUNCH, label="Disparo"),
            ],
        )
        self.conteudos_retrato = conteudos
        for i, c in enumerate(conteudos):
            c.visible = i == self.aba_retrato
        return ft.SafeArea(expand=True, content=ft.Column(
            [self._barra_superior(), *conteudos, self._faixa_status(), self.nav], expand=True, spacing=0))

    def _faixa_status_cartao(self):
        return C.cartao(ft.Column([self.lbl_resumo, self.lbl_prog, self.barra], spacing=6), padding=12)

    def ao_trocar_aba_retrato(self, e):
        self.aba_retrato = e.control.selected_index
        for i, c in enumerate(self.conteudos_retrato):
            c.visible = i == self.aba_retrato
        self.page.update()

    # =========================================================================
    # SINCRONIZAÇÃO DO ESTADO COM OS CONTROLES
    # =========================================================================

    def _sincronizar(self):
        """Atualiza textos, cores e botões a partir do estado. Pode ser chamada a qualquer momento."""
        e = self.estado

        # grupos
        if self.erro_grupos:
            self.lbl_contagem.value = self.erro_grupos
        elif self.carregando:
            self.lbl_contagem.value = "Carregando grupos..."
        else:
            self.lbl_contagem.value = e.texto_contagem()
        for seg, titulo in zip(self.segmentos, e.titulos_abas()):
            seg.label = ft.Text(titulo, size=12)
        self.btn_recarregar.disabled = self.carregando or self.ocupado is not None
        self.lbl_usuario.value = self.usuario
        self._sincronizar_resumo()

        # imagens
        if e.imagens:
            nomes = ", ".join(os.path.basename(p) for p in e.imagens)
            self.lbl_imagens.value = f"📎 {len(e.imagens)} imagem(ns): {nomes}"
        else:
            self.lbl_imagens.value = "Nenhuma imagem anexada"
        self.btn_limpar_img.disabled = not e.imagens

        # preview e teste
        self._sincronizar_preview()
        self.btn_teste.content = "⏳ Enviando teste..." if self.teste_ocupado else "🧪 Enviar teste para mim"
        self.btn_teste.disabled = self.teste_ocupado

        # agendamento
        self._sincronizar_agenda()

        # botões de disparo
        self._sincronizar_botoes()

        # progresso
        self.lbl_prog.value = self.prog_texto
        self.barra.value = self.prog_valor
        self.page.update()

    def _sincronizar_resumo(self):
        texto, ok = self.estado.resumo_selecao()
        self.lbl_resumo.value = texto
        self.lbl_resumo.color = T.SUCESSO_TEXTO if ok else T.ERRO_TEXTO

    def _sincronizar_botoes(self):
        e = self.estado
        ocupado = self.ocupado is not None
        self.btn_iniciar.disabled = ocupado
        self.btn_pausar.disabled = self.ocupado != "disparo"
        self.btn_pausar.content = "▶ Retomar" if self.pausado else "⏸ Pausar"
        self.btn_cancelar.disabled = self.ocupado != "disparo"

        n = len(e.falhas_ultimo)
        self.btn_reenviar.visible = n > 0 and self.ocupado != "disparo"
        self.btn_reenviar.disabled = ocupado
        if n:
            self.btn_reenviar.content = f"🔁 Reenviar para os {n} que falharam"

        ultimo = preferencias.carregar_ultimo_disparo()
        if not ultimo:
            self.btn_apagar.disabled = True
            self.btn_editar.disabled = True
            self.lbl_ultimo.value = "Nenhum disparo recente para apagar ou editar"
            return
        agendado = bool(ultimo.get("agendado"))
        n_msgs = sum(len(x["ids"]) for x in ultimo["envios"])
        self.btn_apagar.content = "🗑 Cancelar agendamentos" if agendado else "🗑 Apagar último disparo"
        self.btn_apagar.disabled = ocupado
        # Disparos feitos antes do recurso de edição não guardaram o texto original
        self.btn_editar.disabled = ocupado or "mensagem" not in ultimo
        self.lbl_ultimo.value = (
            f"Último disparo: {ultimo.get('data', '?')} • {len(ultimo['envios'])} grupo(s), "
            f"{n_msgs} mensagem(ns) {'agendada(s)' if agendado else 'enviada(s)'}"
        )

    def _datas_do_form(self):
        """(datas locais, erro) conforme o formulário de agendamento"""
        primeira = datetime.combine(self.ag_data, self.ag_hora)
        try:
            dias = max(1, min(int(self.dias or 1), 365))
        except ValueError:
            dias = 1
        return agendamento.calcular_datas_agendamento(primeira, self.repetir, dias, self.ag_final)

    def _sincronizar_agenda(self):
        self.box_agenda.visible = self.modo == "agendar"
        self.btn_data.content = self.ag_data.strftime("%d/%m/%Y")
        self.btn_hora.content = self.ag_hora.strftime("%H:%M")
        self.btn_final.content = self.ag_final.strftime("%d/%m/%Y")
        self.btn_final.disabled = not self.repetir
        self.tf_dias.disabled = not self.repetir
        if not self.repetir:
            self.lbl_repeticao.value = ""
            return
        datas, erro = self._datas_do_form()
        if erro:
            self.lbl_repeticao.color = T.ATENCAO_TEXTO
            self.lbl_repeticao.value = f"⚠️ {erro}"
        else:
            self.lbl_repeticao.color = T.TEXTO_2
            self.lbl_repeticao.value = (
                f"🔁 {len(datas)} envio(s) por grupo: {agendamento.formatar_datas_resumo(datas)}")

    def _spans_formatados(self, mensagem):
        spans = []
        for trecho, formatos in telegram_para_segmentos(mensagem):
            spans.append(ft.TextSpan(text=trecho, style=ft.TextStyle(
                weight=ft.FontWeight.BOLD if "b" in formatos else None,
                italic=True if "i" in formatos else None,
                decoration=ft.TextDecoration.LINE_THROUGH if "s" in formatos else None,
                font_family="monospace" if "m" in formatos else None,
                bgcolor=T.CARD_DESTAQUE if "m" in formatos else None,
            )))
        return spans

    def _sincronizar_preview(self):
        tipo = self.preview[0]
        if tipo == "ok":
            _, nome_grupo, mensagem, n_imagens = self.preview
            spans = [ft.TextSpan(text=f"📝 Preview para {nome_grupo}:\n\n",
                                 style=ft.TextStyle(weight=ft.FontWeight.BOLD, color=T.AMARELO_FORTE))]
            if n_imagens:
                spans.append(ft.TextSpan(
                    text=f"📎 {n_imagens} imagem(ns) anexada(s) (a mensagem abaixo será a legenda)\n\n",
                    style=ft.TextStyle(color=T.TEXTO_2)))
            spans += self._spans_formatados(mensagem)
            self.txt_preview.value = None
            self.txt_preview.spans = spans
        else:
            self.txt_preview.spans = []
            self.txt_preview.value = (self.preview[1] if tipo == "aviso"
                                      else "Selecione um grupo para ver o preview")

    # =========================================================================
    # UTILITÁRIOS
    # =========================================================================

    def log(self, texto):
        linha = f"[{datetime.now().strftime('%H:%M:%S')}] {texto}"
        print(linha)
        self.logs.append(linha)
        del self.logs[:-500]

    def _agendar_salvar(self):
        """Grava as preferências depois de uma pausa nas alterações"""
        self._versao_salvar += 1
        self.page.run_task(self._salvar_depois, self._versao_salvar)

    async def _salvar_depois(self, versao):
        await asyncio.sleep(0.4)
        if versao == self._versao_salvar:
            self.salvar_agora()

    def salvar_agora(self):
        erro = self.estado.salvar_preferencias(self.texto_msg)
        if erro:
            self.log(f"⚠️ Erro ao salvar preferências: {erro}")

    # =========================================================================
    # CONTA
    # =========================================================================

    async def confirmar_logout(self, e=None):
        if await C.confirmar(self.page, "Confirmar Logout",
                             "Deseja realmente sair?\n\nVocê precisará fazer login novamente.",
                             sim="Sair"):
            self.log("🚪 Fazendo logout...")
            self.salvar_agora()
            await self.srv.sair()
            await self.app.ao_sair()

    async def configurar_fuso(self, e=None):
        atual = self.estado.prefs["fuso_horas"]
        texto = f"{atual:g}"
        resposta = await C.pedir_texto(
            self.page, "Fuso horário",
            "Horas em relação ao UTC (Brasília = -3)", valor=texto)
        if resposta is None:
            return
        try:
            horas = float(resposta.replace(",", "."))
            if not -12 <= horas <= 14:
                raise ValueError
        except ValueError:
            await C.aviso(self.page, "Atenção", "Informe um número entre -12 e 14 (Brasília = -3).")
            return
        self.estado.prefs["fuso_horas"] = int(horas) if horas == int(horas) else horas
        agendamento.definir_fuso(self.estado.prefs["fuso_horas"])
        self.salvar_agora()
        self._sincronizar()
        C.aviso_rapido(self.page, f"Fuso horário: UTC{horas:+g}")

    def ao_lembrar(self, e):
        self._definir_lembrar(bool(e.control.value))

    def ao_lembrar_menu(self, e):
        self._definir_lembrar(not self.estado.manter)

    def _definir_lembrar(self, valor):
        self.estado.prefs["manter_grupos_selecionados"] = valor
        self.chk_lembrar.value = valor
        self.mi_lembrar.checked = valor
        self.salvar_agora()
        self.page.update()

    # =========================================================================
    # GRUPOS
    # =========================================================================

    def _opcoes_ano(self):
        return [("Todos", "Todos")] + [(a, a) for a in self.estado.anos]

    def _valor_ano(self):
        return self.estado.filtro_ano

    async def carregar_grupos(self, e=None):
        self.carregando = True
        self.erro_grupos = ""
        self._sincronizar()
        self.log("Carregando grupos do Telegram...")
        try:
            grupos = await self.srv.carregar_grupos()
        except Exception as ex:
            self.carregando = False
            self.erro_grupos = "❌ Não foi possível carregar os grupos"
            self.log(f"❌ Erro ao carregar grupos: {ex}")
            self._sincronizar()
            await C.aviso(self.page, "Erro", f"Erro ao carregar grupos:\n{ex}")
            return

        self.estado.receber_grupos(grupos)
        self.carregando = False
        self.dd_ano.options = [ft.DropdownOption(key=k, text=t) for k, t in self._opcoes_ano()]
        self.dd_ano.value = self._valor_ano()
        self._renderizar_lista()
        self._sincronizar()
        self.log(f"✅ {len(grupos)} grupos carregados com sucesso")

    async def carregar_usuario(self):
        try:
            texto = await self.srv.info_usuario()
            if texto:
                self.usuario = texto
                self.lbl_usuario.value = texto
                self.page.update()
        except Exception as ex:
            self.log(f"⚠️ Erro ao buscar info do usuário: {ex}")

    def _linha_grupo(self, g):
        e = self.estado
        fora = e.aba == ABA_MARCADOS and not e.grupo_passa_filtro_atual(g)

        chk = ft.Checkbox(value=g['id'] in e.ids_selecionados)

        tags = f"👤 {g['nome_aluno']}"
        if g['tipo'] != 'Outro':
            tags += f"  •  📋 {g['tipo']}"
        if g.get('ultima_msg_ts'):
            tags += f"  •  🕒 {agendamento.timestamp_para_texto(g['ultima_msg_ts'])}"
        linha_tags = [ft.Text(tags, size=12, color=T.TEXTO_APAGADO)]
        if g['modalidade'] != 'Outro':
            cor = T.COR_MODALIDADE.get(g['modalidade'], T.STATUS_NAO_INICIADA)
            linha_tags.append(ft.Container(
                content=ft.Text(g['modalidade'], size=11, weight=ft.FontWeight.BOLD, color="#ffffff"),
                bgcolor=cor, border_radius=ft.BorderRadius.all(8),
                padding=ft.Padding.symmetric(horizontal=8, vertical=1)))

        nome = f"⭐ {g['nome']}" if fora else g['nome']
        linha = ft.Container(
            padding=ft.Padding.symmetric(horizontal=8, vertical=6),
            bgcolor=T.AMARELO_SUAVE if fora else None,
            border=ft.Border.only(left=ft.BorderSide(3, T.AMARELO)) if fora else None,
            tooltip="Marcado, mas fora do filtro atual" if fora else None,
            content=ft.Row([
                chk,
                ft.Column([
                    ft.Text(nome, size=14, weight=ft.FontWeight.BOLD, max_lines=2,
                            overflow=ft.TextOverflow.ELLIPSIS),
                    ft.Row(linha_tags, spacing=8, wrap=True, run_spacing=2),
                ], spacing=2, expand=True),
            ], vertical_alignment=ft.CrossAxisAlignment.CENTER, spacing=4),
        )

        def ao_marcar(ev, gid=g['id'], ln=linha):
            self._ao_alternar_grupo(gid, bool(ev.control.value), ln)

        def ao_tocar(ev, gid=g['id'], ln=linha, c=chk):
            c.value = not c.value
            self._ao_alternar_grupo(gid, bool(c.value), ln)

        chk.on_change = ao_marcar
        linha.on_click = ao_tocar
        return linha

    def _renderizar_lista(self):
        """Refaz a lista de grupos conforme a aba atual"""
        e = self.estado
        grupos = e.grupos_da_aba_atual()
        self.aviso_lista.content.value = e.texto_lista_vazia()
        self.aviso_lista.visible = not grupos and not self.carregando
        self.lista.controls = [self.aviso_lista] + [self._linha_grupo(g) for g in grupos]
        self._visiveis = len(grupos)

    def _ao_alternar_grupo(self, grupo_id, marcado, linha):
        """Marca/desmarca um grupo. Nas abas Marcados/Não marcados o item some na hora
        (sem refazer a lista, para não perder a posição da rolagem)."""
        e = self.estado
        e.alternar_grupo(grupo_id, marcado)

        if (e.aba == ABA_MARCADOS and not marcado) or (e.aba == ABA_NAO_MARCADOS and marcado):
            linha.visible = False
            self._visiveis -= 1
            if self._visiveis <= 0:
                self.aviso_lista.visible = True

        for seg, titulo in zip(self.segmentos, e.titulos_abas()):
            seg.label = ft.Text(titulo, size=12)
        self._sincronizar_resumo()
        self.page.update()
        if e.manter:
            self._agendar_salvar()

    def _refiltrar(self):
        self.estado.aplicar_filtros()
        self._renderizar_lista()
        self._sincronizar()
        if self.estado.manter:
            self._agendar_salvar()

    def ao_tipo(self, e):
        self.estado.filtro_tipo = e.control.value
        self._refiltrar()

    def ao_modalidade(self, e):
        self.estado.filtro_modalidade = e.control.value
        self._refiltrar()

    def ao_ano(self, e):
        self.estado.filtro_ano = e.control.value
        self._refiltrar()

    def ao_nome(self, e):
        self.estado.filtro_nome = e.control.value or ""
        self._versao_filtro += 1
        self.page.run_task(self._filtrar_depois, self._versao_filtro)

    async def _filtrar_depois(self, versao):
        await asyncio.sleep(0.25)  # espera uma pausa na digitação
        if versao == self._versao_filtro:
            self._refiltrar()

    def ao_ordenar(self, e):
        self.estado.ordenacao = int(e.control.value)
        self._renderizar_lista()
        self.page.update()
        if self.estado.manter:
            self._agendar_salvar()

    def ao_trocar_aba(self, e):
        selecionado = list(e.control.selected)
        if not selecionado:
            return
        self.estado.aba = int(selecionado[0])
        self._renderizar_lista()
        self.page.update()

    def selecionar_todos(self, e=None):
        n = self.estado.alternar_grupos_visiveis(True)
        self._renderizar_lista()
        self._sincronizar()
        self.log(f"✓ {n} grupo(s) selecionado(s)")
        if self.estado.manter:
            self._agendar_salvar()

    def desmarcar_todos(self, e=None):
        n = self.estado.alternar_grupos_visiveis(False)
        self._renderizar_lista()
        self._sincronizar()
        self.log(f"✗ {n} grupo(s) desmarcado(s)")
        if self.estado.manter:
            self._agendar_salvar()

    # =========================================================================
    # MENSAGEM
    # =========================================================================

    def ao_mudar_msg(self, e):
        self.texto_msg = e.control.value or ""
        self._agendar_salvar()

    def ao_mudar_selecao(self, e):
        sel = e.selection
        if sel is not None and sel.base_offset >= 0 and sel.extent_offset >= 0:
            self.sel = (min(sel.base_offset, sel.extent_offset), max(sel.base_offset, sel.extent_offset))

    async def formatar(self, marcador):
        """Aplica negrito/itálico/etc. à seleção (ou insere o par de marcadores no cursor)"""
        texto = self.tf_msg.value or ""
        inicio, fim = self.sel
        if inicio < 0 or fim < 0:  # sem informação de cursor: vai para o fim do texto
            inicio = fim = len(texto)
        novo, ini, fim = aplicar_formatacao(texto, inicio, fim, marcador)
        self.tf_msg.value = novo
        self.tf_msg.selection = ft.TextSelection(base_offset=ini, extent_offset=fim)
        self.texto_msg = novo
        self.sel = (ini, fim)
        self.page.update()
        try:
            await self.tf_msg.focus()
        except Exception:
            pass
        self._agendar_salvar()

    # ----- modelos

    def _opcoes_modelo(self):
        return [("-1", "— Escolha um modelo —")] + [(str(i), m["nome"]) for i, m in enumerate(self.estado.modelos)]

    def _recarregar_modelos(self, selecionar=None):
        modelos = self.estado.modelos
        self.modelo_sel = "-1"
        if selecionar:
            for i, m in enumerate(modelos):
                if m["nome"] == selecionar:
                    self.modelo_sel = str(i)
        self.dd_modelo.options = [ft.DropdownOption(key=k, text=t) for k, t in self._opcoes_modelo()]
        self.dd_modelo.value = self.modelo_sel
        self.page.update()

    async def ao_escolher_modelo(self, e):
        self.modelo_sel = e.control.value
        indice = int(self.modelo_sel)
        if indice < 0:
            return
        modelo = self.estado.modelos[indice]
        atual = (self.tf_msg.value or "").strip()
        # Não apagar em silêncio um texto que ainda não foi guardado
        if atual and atual != modelo["texto"].strip():
            if not await C.confirmar(self.page, "Usar modelo",
                                     f"Substituir o texto atual da mensagem pelo modelo \"{modelo['nome']}\"?"):
                self.modelo_sel = "-1"
                self.dd_modelo.value = "-1"
                self.page.update()
                return
        self.tf_msg.value = modelo["texto"]
        self.texto_msg = modelo["texto"]
        self.sel = (-1, -1)
        self.page.update()
        self._agendar_salvar()
        self.log(f"📄 Modelo \"{modelo['nome']}\" carregado")

    async def salvar_modelo(self, e=None):
        """Guarda o texto atual da mensagem como modelo (só o texto; imagens não entram)"""
        texto = (self.tf_msg.value or "").strip()
        if not texto:
            await C.aviso(self.page, "Atenção", "Digite o texto da mensagem antes de salvar como modelo.")
            return
        indice = int(self.modelo_sel)
        sugerido = self.estado.modelos[indice]["nome"] if indice >= 0 else ""
        nome = await C.pedir_texto(self.page, "Salvar modelo", "Nome do modelo:", valor=sugerido)
        if not nome:
            return
        existente = self.estado.modelo_por_nome(nome)
        if existente and not await C.confirmar(
                self.page, "Substituir modelo",
                f"Já existe um modelo chamado \"{existente['nome']}\". Substituir o texto dele?"):
            return
        try:
            nome = self.estado.salvar_modelo(nome, texto)
        except OSError as ex:
            await C.aviso(self.page, "Erro", f"Não foi possível salvar o modelo:\n{ex}")
            return
        self._recarregar_modelos(selecionar=nome)
        self.log(f"💾 Modelo \"{nome}\" salvo")

    async def excluir_modelo(self, e=None):
        indice = int(self.modelo_sel)
        if indice < 0:
            await C.aviso(self.page, "Atenção", "Escolha na lista o modelo que deseja excluir.")
            return
        modelo = self.estado.modelos[indice]
        if not await C.confirmar(self.page, "Excluir modelo",
                                 f"Excluir o modelo \"{modelo['nome']}\"?\n\nEssa ação não pode ser desfeita.",
                                 sim="Excluir", perigo=True):
            return
        try:
            self.estado.excluir_modelo(modelo)
        except OSError as ex:
            await C.aviso(self.page, "Erro", f"Não foi possível salvar a lista de modelos:\n{ex}")
        self._recarregar_modelos()
        self.log(f"🗑 Modelo \"{modelo['nome']}\" excluído")

    # ----- imagens

    async def anexar_imagens(self, e=None):
        if self._picker is None:
            self._picker = ft.FilePicker()
        arquivos = await self._picker.pick_files(
            dialog_title="Selecionar Imagens", file_type=ft.FilePickerFileType.IMAGE, allow_multiple=True)
        caminhos = [f.path for f in (arquivos or []) if f.path]
        if caminhos:
            self.estado.imagens = caminhos
            self._sincronizar()
            self.log(f"📎 {len(caminhos)} imagem(ns) anexada(s)")

    def limpar_imagens(self, e=None):
        self.estado.imagens = []
        self._sincronizar()
        self.log("🗑 Imagens removidas")

    # ----- preview e teste

    def atualizar_preview(self, e=None):
        mensagem = (self.tf_msg.value or "").strip()
        imagens = self.estado.imagens
        if not mensagem and not imagens:
            self.preview = ("aviso", "⚠️ Digite uma mensagem ou anexe uma imagem primeiro")
        else:
            selecionados = self.estado.obter_grupos_selecionados()
            if not selecionados:
                self.preview = ("aviso", "⚠️ Selecione pelo menos um grupo")
            else:
                exemplo = selecionados[0]
                texto = GroupManager.personalizar_mensagem_grupo(mensagem, exemplo.get('nome_aluno', 'Nome'))
                self.preview = ("ok", exemplo['nome'], texto, len(imagens))
        self._sincronizar_preview()
        self.page.update()

    async def enviar_teste(self, e=None):
        """Envia a mensagem para as Mensagens Salvas, personalizada como no 1º grupo selecionado"""
        template = (self.tf_msg.value or "").strip()
        if not template and not self.estado.imagens:
            await C.aviso(self.page, "Atenção", "Digite uma mensagem ou anexe uma imagem para testar")
            return
        if not self.srv.client:
            await C.aviso(self.page, "Atenção", "Não há conexão com o Telegram.")
            return
        # Fiel ao envio real: grupo sem nome de aluno sai com ele vazio (só sem grupo usa "Nome")
        selecionados = self.estado.obter_grupos_selecionados()
        nome_aluno = selecionados[0].get('nome_aluno', '') if selecionados else "Nome"
        mensagem = GroupManager.personalizar_mensagem_grupo(template, nome_aluno)

        self.teste_ocupado = True
        self._sincronizar()
        try:
            await servico.enviar_teste(self.srv.client, mensagem, list(self.estado.imagens))
        except Exception as ex:
            self.teste_ocupado = False
            self._sincronizar()
            self.log(f"❌ Erro ao enviar teste: {ex}")
            await C.aviso(self.page, "Erro", f"Não foi possível enviar o teste:\n{ex}")
            return
        self.teste_ocupado = False
        self.prog_texto = "🧪 Teste enviado para as suas Mensagens Salvas"
        self._sincronizar()
        self.log("🧪 Teste enviado para as Mensagens Salvas")

    # =========================================================================
    # AGENDAMENTO
    # =========================================================================

    def ao_mudar_modo(self, e):
        self.modo = e.control.value
        self._sincronizar_agenda()
        self.page.update()

    def ao_mudar_repetir(self, e):
        self.repetir = bool(e.control.value)
        self._sincronizar_agenda()
        self.page.update()

    def ao_mudar_dias(self, e):
        self.dias = e.control.value or ""
        self._sincronizar_agenda()
        self.page.update()

    def _abrir_data(self, atual, minimo, ao_escolher):
        hoje = datetime.combine(minimo, time())
        valor = max(atual, minimo)

        def mudou(ev):
            v = ev.control.value
            ao_escolher(v.date() if isinstance(v, datetime) else v)
            self._sincronizar_agenda()
            self.page.update()

        self.page.show_dialog(ft.DatePicker(
            value=datetime.combine(valor, time()), first_date=hoje,
            last_date=hoje + timedelta(days=3650), on_change=mudou))

    def escolher_data(self, e=None):
        def definir(d):
            self.ag_data = d
        self._abrir_data(self.ag_data, agendamento.agora_local().date(), definir)

    def escolher_data_final(self, e=None):
        def definir(d):
            self.ag_final = d
        self._abrir_data(self.ag_final, self.ag_data, definir)

    def escolher_hora(self, e=None):
        def mudou(ev):
            self.ag_hora = ev.control.value
            self._sincronizar_agenda()
            self.page.update()
        self.page.show_dialog(ft.TimePicker(value=self.ag_hora, on_change=mudou))

    # =========================================================================
    # DISPARO
    # =========================================================================

    async def iniciar_disparo(self, e=None):
        """Inicia disparo em grupos (imediato ou agendado via Telegram)"""
        est = self.estado
        selecionados = est.obter_grupos_selecionados()
        if not selecionados:
            await C.aviso(self.page, "Atenção", "Selecione pelo menos um grupo")
            return

        mensagem = (self.tf_msg.value or "").strip()
        if not mensagem and not est.imagens:
            await C.aviso(self.page, "Atenção", "Digite uma mensagem ou anexe pelo menos uma imagem")
            return

        # Determinar se é agendado e montar as datas (uma por envio)
        schedule_dates = None
        datas_locais = []
        data_fmt = None
        if self.modo == "agendar":
            datas_locais, erro_datas = self._datas_do_form()
            if erro_datas:
                await C.aviso(self.page, "Atenção", erro_datas)
                return
            if datas_locais[0] <= agendamento.agora_local():
                await C.aviso(self.page, "Atenção", "O horário agendado deve ser no futuro.")
                return
            schedule_dates = [agendamento.local_para_utc(d) for d in datas_locais]
            data_fmt = datas_locais[0].strftime("%d/%m/%Y às %H:%M")

        repete = len(datas_locais) > 1
        envios_por_grupo = len(datas_locais) if schedule_dates else 1

        # Texto de confirmação
        resumo = GroupManager.formatar_resumo_grupos(selecionados)
        total_mensagens = len(selecionados) * envios_por_grupo
        tempo_estimado = calcular_tempo_estimado(total_mensagens, RATE_LIMIT_DELAY)
        info_imagens = f"\n📎 {len(est.imagens)} imagem(ns) anexada(s)" if est.imagens else ""

        if schedule_dates:
            info_repeticao = ""
            if repete:
                info_repeticao = (
                    f"\n🔁 Repetir a cada {int(self.dias or 1)} dia(s) até {datas_locais[-1].strftime('%d/%m/%Y')}"
                    f"\n     {envios_por_grupo} envios por grupo ({total_mensagens} mensagens no total)"
                    f"\n     Datas: {agendamento.formatar_datas_resumo(datas_locais)}"
                )
            cabecalho = (
                f"Deseja AGENDAR o disparo para {len(selecionados)} grupo(s)?\n\n"
                f"📅 {'Primeiro envio' if repete else 'Data/Hora'}: {data_fmt}{info_repeticao}{info_imagens}\n\n"
                "⚠️ O Telegram enviará automaticamente no horário. Espere o agendamento terminar antes de fechar o app.\n"
            )
        else:
            cabecalho = f"Deseja enviar mensagem para {len(selecionados)} grupo(s)?{info_imagens}\n"

        texto_confirmacao = f"""{cabecalho}
Resumo:
• Administrativos: {resumo['administrativo']}
• Estratégia: {resumo['estrategia']}
• Pedagógicos: {resumo['pedagogico']}
• [AE]: {resumo['ae']}
• [AR]: {resumo['ar']}
• [AE + AR]: {resumo['ae_ar']}
⏱ Tempo estimado: {tempo_estimado}""".strip()

        if not await C.confirmar(self.page, "Confirmar Agendamento" if schedule_dates else "Confirmar Disparo",
                                 texto_confirmacao):
            return

        # Guarda os parâmetros do disparo (o reenvio aos que falharam repete a mesma mensagem)
        est.params_ultimo = {
            "mensagem": mensagem,
            "schedule_dates": schedule_dates,
            "imagens": list(est.imagens),
        }
        est.modo_reenvio = False
        self._iniciar_disparo(servico.Disparo(
            self.srv.client, selecionados, mensagem, schedule_dates=schedule_dates,
            imagens=list(est.imagens),
            ao_progresso=self.ao_progresso_disparo, ao_resultado=self.ao_resultado_disparo,
        ))

        if schedule_dates and repete:
            self._definir_progresso(f"📅 Agendando {envios_por_grupo} envios por grupo...")
            self.log(f"📅 Agendando {len(selecionados)} grupo(s): {envios_por_grupo} envios, de {data_fmt} "
                     f"a cada {int(self.dias or 1)} dia(s) até {datas_locais[-1].strftime('%d/%m/%Y')}")
        elif schedule_dates:
            self._definir_progresso(f"📅 Agendando para {data_fmt}...")
            self.log(f"📅 Agendando {len(selecionados)} grupo(s) para {data_fmt}")
        else:
            self._definir_progresso("Enviando mensagens...")
            self.log(f"🚀 Disparo iniciado para {len(selecionados)} grupo(s)")

    def _definir_progresso(self, texto=None, valor=None):
        if texto is not None:
            self.prog_texto = texto
            self.lbl_prog.value = texto
        if valor is not None:
            self.prog_valor = valor
            self.barra.value = valor
        self.page.update()

    def _iniciar_disparo(self, disparo):
        """Começa um disparo novo ou um reenvio e ajusta os botões"""
        self.estado.falhas_ultimo = []  # as falhas anteriores deixam de valer
        self.disparo = disparo
        self.pausado = False
        self.ocupado = "disparo"
        self.prog_valor = 0.0
        self._sincronizar()
        self.page.run_task(self._rodar_disparo)

    async def _rodar_disparo(self):
        try:
            await self.disparo.executar()
        except Exception as ex:
            self.log(f"❌ Erro inesperado no disparo: {ex}")
        await self._finalizar_disparo()

    def ao_progresso_disparo(self, atual, total):
        self.prog_valor = atual / total if total else 0.0
        self.barra.value = self.prog_valor
        if not self.pausado:
            self.prog_texto = f"Enviando: {atual}/{total}"
            self.lbl_prog.value = self.prog_texto
        self.page.update()

    def ao_resultado_disparo(self, nome_grupo, nome_aluno, sucesso, erro):
        if sucesso:
            self.log(f"✅ Enviado para: {nome_grupo} (aluno: {nome_aluno})")
        else:
            self.log(f"❌ Erro ao enviar para {nome_grupo}: {erro}")

    def pausar_disparo(self, e=None):
        if not self.disparo:
            return
        if self.pausado:
            self.disparo.retomar()
            self.pausado = False
            self.prog_texto = "Enviando mensagens..."
            self.log("▶ Disparo retomado")
        else:
            self.disparo.pausar()
            self.pausado = True
            self.prog_texto = "⏸ Pausado"
            self.log("⏸ Disparo pausado")
        self._sincronizar()

    async def cancelar_disparo(self, e=None):
        if not self.disparo:
            return
        if await C.confirmar(self.page, "Confirmar Cancelamento", "Deseja realmente cancelar o disparo?",
                             perigo=True):
            self.disparo.cancelar()
            self.pausado = False
            self.log("⏹ Disparo cancelado pelo usuário")

    async def _finalizar_disparo(self):
        est = self.estado
        disparo = self.disparo
        self.ocupado = None
        self.pausado = False

        # Guarda os IDs enviados (inclusive de disparo cancelado) e libera apagar/editar
        eh_reenvio = est.modo_reenvio
        erro_registro = registro.registrar_ultimo_disparo(disparo, est.params_ultimo, eh_reenvio)
        if erro_registro:
            self.log(f"⚠️ Erro ao salvar registro do último disparo: {erro_registro}")
        est.modo_reenvio = False

        # Grupos que falharam ficam disponíveis para reenvio. Num reenvio cancelado, os que ainda
        # não tinham sido tentados continuam na lista (senão sumiriam sem nunca receber a mensagem)
        falhas = list(disparo.falhas) if disparo else []
        pendentes = list(disparo.pendentes) if (disparo and eh_reenvio) else []
        est.falhas_ultimo = falhas + pendentes

        params = est.params_ultimo
        agendado = bool(params and params["schedule_dates"])

        if falhas:
            self.prog_texto = f"⚠️ Concluído com {len(falhas)} falha(s)"
        elif pendentes:
            self.prog_texto = f"⏹ Reenvio cancelado: {len(pendentes)} grupo(s) ainda sem envio"
        elif disparo and disparo.cancelado:
            self.prog_texto = "⏹ Disparo cancelado"
        elif agendado:
            self.prog_texto = "✅ Mensagens agendadas com sucesso!"
        else:
            self.prog_texto = "✅ Disparo concluído!"
        self._sincronizar()

        if falhas:
            nomes = "\n".join(f"• {f['grupo']['nome']}: {f['erro']}" for f in falhas[:10])
            if len(falhas) > 10:
                nomes += f"\n… e mais {len(falhas) - 10}"
            self.log(f"⚠️ Disparo concluído com {len(falhas)} grupo(s) com falha")
            await C.aviso(self.page, "Concluído com falhas",
                          f"{len(falhas)} grupo(s) com falha:\n\n{nomes}\n\n"
                          "Use o botão \"Reenviar para os que falharam\" para tentar de novo só neles.")
        elif pendentes:
            self.log(f"⏹ Reenvio cancelado: {len(pendentes)} grupo(s) continuam na lista de reenvio")
        elif disparo and disparo.cancelado:
            pass
        elif agendado:
            self.log("📅 Mensagens agendadas no Telegram com sucesso!")
            await C.aviso(self.page, "Agendado",
                          "Mensagens agendadas com sucesso!\n\nO Telegram enviará no horário escolhido. "
                          "Você pode fechar o aplicativo.")
        else:
            self.log("🎉 Disparo finalizado com sucesso!")
            await C.aviso(self.page, "Sucesso", "Disparo de mensagens concluído!")

    async def reenviar_falhas(self, e=None):
        """Repete a mesma mensagem só nos grupos que falharam (e só nas datas que faltaram)"""
        est = self.estado
        falhas = est.falhas_ultimo
        params = est.params_ultimo
        if not falhas or not params:
            return

        agendado = params["schedule_dates"] is not None
        # Agendamento: datas que já passaram não podem mais ser agendadas
        if agendado:
            agora = datetime.now(timezone.utc)
            if any(d is not None and d <= agora for f in falhas for d in f["datas"]):
                await C.aviso(self.page, "Atenção",
                              "Algumas datas desses agendamentos já passaram e não podem ser reenviadas.\n\n"
                              "Selecione esses grupos e faça um novo agendamento.")
                return

        n_msgs = sum(len(f["datas"]) for f in falhas)
        nomes = "\n".join(f"• {f['grupo']['nome']}" for f in falhas[:10])
        if len(falhas) > 10:
            nomes += f"\n… e mais {len(falhas) - 10}"
        if not await C.confirmar(
                self.page, "Reenviar para os que falharam",
                f"Reenviar a mensagem para os {len(falhas)} grupo(s) que falharam?\n\n{nomes}\n\n"
                f"{n_msgs} mensagem(ns) {'a agendar' if agendado else 'a enviar'}. "
                "Os grupos que já receberam não serão afetados."):
            return

        est.modo_reenvio = True
        self._iniciar_disparo(servico.Disparo(
            self.srv.client, [f["grupo"] for f in falhas], params["mensagem"],
            schedule_dates=params["schedule_dates"], imagens=params["imagens"],
            datas_por_grupo={f["grupo"]["id"]: f["datas"] for f in falhas},
            ao_progresso=self.ao_progresso_disparo, ao_resultado=self.ao_resultado_disparo,
        ))
        self._definir_progresso("🔁 Reenviando para os que falharam...")
        self.log(f"🔁 Reenviando para {len(falhas)} grupo(s) que falharam")

    # =========================================================================
    # APAGAR / EDITAR O ÚLTIMO DISPARO
    # =========================================================================

    def _ao_progresso_lote(self, rotulo):
        def ao_progresso(atual, total):
            self.prog_valor = atual / total if total else 0.0
            self.prog_texto = f"{rotulo}: {atual}/{total} grupo(s)"
            self.barra.value = self.prog_valor
            self.lbl_prog.value = self.prog_texto
            self.page.update()
        return ao_progresso

    def _entidades(self):
        return {g['id']: g['entity'] for g in self.estado.todos_grupos}

    async def apagar_ultimo_disparo(self, e=None):
        """Apaga (para todos) as mensagens do último disparo, ou cancela os agendamentos"""
        ultimo = preferencias.carregar_ultimo_disparo()
        if not ultimo:
            self._sincronizar()
            return
        if not self.srv.client:
            await C.aviso(self.page, "Atenção", "Não há conexão com o Telegram.")
            return

        envios = ultimo["envios"]
        agendado = bool(ultimo.get("agendado"))
        n_msgs = sum(len(x["ids"]) for x in envios)

        if agendado:
            titulo = "Cancelar agendamentos"
            texto = (
                f"Cancelar os agendamentos do disparo de {ultimo.get('data', '?')}?\n\n"
                f"• {len(envios)} grupo(s), {n_msgs} mensagem(ns) agendada(s)\n\n"
                "⚠️ Só dá para cancelar o que o Telegram ainda não enviou. "
                "Mensagens que já saíram no horário agendado NÃO são apagadas por aqui."
            )
        else:
            titulo = "Apagar último disparo"
            texto = (
                f"Apagar as mensagens do disparo de {ultimo.get('data', '?')}?\n\n"
                f"• {len(envios)} grupo(s), {n_msgs} mensagem(ns)\n\n"
                "⚠️ As mensagens serão apagadas PARA TODOS os participantes dos grupos. "
                "Não dá para desfazer."
            )
        if not await C.confirmar(self.page, titulo, texto, sim="Confirmar", perigo=True):
            return

        self.ocupado = "apagar"
        self.prog_valor = 0.0
        self.prog_texto = "🗑 Apagando mensagens..."
        self._sincronizar()
        self.log(f"🗑 Apagando último disparo: {len(envios)} grupo(s), {n_msgs} mensagem(ns)")

        try:
            apagados, erros = await servico.apagar_envios(
                self.srv.client, envios, agendado, self._entidades(), self._ao_progresso_lote("Apagando"))
        except Exception as ex:
            apagados, erros = [], [f"Erro inesperado: {ex}"]

        # O que foi apagado sai do registro; o que falhou fica para nova tentativa
        restantes = [x for x in envios if x["grupo_id"] not in set(apagados)]
        try:
            if restantes:
                ultimo["envios"] = restantes
                preferencias.salvar_ultimo_disparo(ultimo)
            else:
                preferencias.apagar_registro_ultimo_disparo()
        except OSError as ex:
            self.log(f"⚠️ Erro ao atualizar registro do último disparo: {ex}")

        self.ocupado = None
        if erros:
            self.prog_texto = f"⚠️ Concluído com {len(erros)} erro(s)"
            self._sincronizar()
            self.log(f"⚠️ Apagar disparo: {len(apagados)} grupo(s) ok, {len(erros)} com erro")
            detalhes = "\n".join(f"• {x}" for x in erros[:10])
            if len(erros) > 10:
                detalhes += f"\n… e mais {len(erros) - 10}"
            await C.aviso(self.page, "Concluído com erros",
                          f"{len(apagados)} grupo(s) concluído(s), {len(erros)} com erro:\n\n{detalhes}\n\n"
                          "Os grupos com erro continuam registrados: clique no botão de novo para tentar outra vez.")
        else:
            self.prog_valor = 1.0
            self.prog_texto = "✅ Último disparo apagado"
            self._sincronizar()
            self.log(f"✅ Último disparo apagado em {len(apagados)} grupo(s)")
            await C.aviso(self.page, "Concluído", f"Mensagens apagadas em {len(apagados)} grupo(s).")

    async def _pedir_novo_texto(self, texto_atual, n_imagens, n_grupos):
        """Diálogo com o texto do disparo para editar. Retorna o novo texto, ou None se cancelou."""
        alvo = "a legenda das imagens" if n_imagens else "o texto das mensagens"
        aviso = ft.Text(
            f"Troca {alvo} do último disparo em {n_grupos} grupo(s). "
            "{nome} e {aluno} continuam funcionando.\n"
            "• As mensagens aparecem como \"editada\" no Telegram.\n"
            "• As imagens não podem ser trocadas, só o texto.\n"
            "• O Telegram pode limitar o tempo para editar mensagens já enviadas.",
            size=12, color=T.TEXTO_2)
        caixa = C.campo(valor=texto_atual, multiline=True, min_lines=6, max_lines=12)
        erro = ft.Text("", size=12, color=T.ERRO_TEXTO)

        def validar():
            if not (caixa.value or "").strip() and not n_imagens:  # só imagens pode ficar sem texto
                erro.value = "O texto da mensagem não pode ficar vazio."
                self.page.update()
                return False
            return True

        resposta = await C.dialogo(
            self.page, "Editar último disparo",
            ft.Container(width=self._larg_dialogo(), content=ft.Column([aviso, caixa, erro], spacing=10)),
            [("Cancelar", False, "txt"), ("Continuar", True, "pri")], validar=validar)
        return (caixa.value or "").strip() if resposta else None

    async def editar_ultimo_disparo(self, e=None):
        """Edita o texto das mensagens do último disparo (enviadas ou ainda agendadas)"""
        ultimo = preferencias.carregar_ultimo_disparo()
        if not ultimo:
            self._sincronizar()
            return
        if "mensagem" not in ultimo:
            await C.aviso(self.page, "Editar último disparo",
                          "Este disparo foi feito antes do recurso de edição, então o texto original não foi "
                          "guardado e ele não pode ser editado.\n\nApague-o e faça um novo disparo.")
            return
        if not self.srv.client:
            await C.aviso(self.page, "Atenção", "Não há conexão com o Telegram.")
            return

        envios = ultimo["envios"]
        agendado = bool(ultimo.get("agendado"))
        n_imagens = int(ultimo.get("n_imagens", 0))
        n_msgs = sum(len(x["ids"]) for x in envios)

        novo = await self._pedir_novo_texto(ultimo["mensagem"], n_imagens, len(envios))
        if novo is None:
            return

        aviso_agendado = (
            "\n\n⚠️ Só dá para editar o que o Telegram ainda não enviou. Mensagens que já saíram no "
            "horário agendado dão erro aqui."
        ) if agendado else ""
        if not await C.confirmar(
                self.page, "Editar último disparo",
                f"Editar o disparo de {ultimo.get('data', '?')}?\n\n"
                f"• {len(envios)} grupo(s), {n_msgs} mensagem(ns)\n\n"
                f"Novo texto:\n{novo[:300]}{'…' if len(novo) > 300 else ''}{aviso_agendado}"):
            return

        alunos = {g['id']: g.get('nome_aluno', '') for g in self.estado.todos_grupos}
        self.ocupado = "editar"
        self.prog_valor = 0.0
        self.prog_texto = "✏️ Editando mensagens..."
        self._sincronizar()
        self.log(f"✏️ Editando último disparo: {len(envios)} grupo(s), {n_msgs} mensagem(ns)")

        try:
            editados, erros = await servico.editar_envios(
                self.srv.client, envios, agendado, self._entidades(), novo, alunos, n_imagens,
                ultimo.get("datas", []), self._ao_progresso_lote("Editando"))
        except Exception as ex:
            editados, erros = [], [f"Erro inesperado: {ex}"]

        # O registro passa a ter o texto novo, para a próxima edição já abrir com ele.
        # Repetir a edição com o mesmo texto só refaz os grupos que falharam.
        if editados:
            ultimo["mensagem"] = novo
            try:
                preferencias.salvar_ultimo_disparo(ultimo)
            except OSError as ex:
                self.log(f"⚠️ Erro ao atualizar registro do último disparo: {ex}")

        self.ocupado = None
        if erros:
            self.prog_texto = f"⚠️ Edição concluída com {len(erros)} erro(s)"
            self._sincronizar()
            self.log(f"⚠️ Editar disparo: {len(editados)} grupo(s) ok, {len(erros)} com erro")
            detalhes = "\n".join(f"• {x}" for x in erros[:10])
            if len(erros) > 10:
                detalhes += f"\n… e mais {len(erros) - 10}"
            await C.aviso(self.page, "Concluído com erros",
                          f"{len(editados)} grupo(s) editado(s), {len(erros)} com erro:\n\n{detalhes}\n\n"
                          "Para tentar de novo nos que falharam, clique em Editar e confirme o mesmo texto: "
                          "os grupos que já foram editados são ignorados.")
        else:
            self.prog_valor = 1.0
            self.prog_texto = "✅ Último disparo editado"
            self._sincronizar()
            self.log(f"✅ Último disparo editado em {len(editados)} grupo(s)")
            await C.aviso(self.page, "Concluído", f"Mensagens editadas em {len(editados)} grupo(s).")

"""
Lógica do Telegram do app de celular (portada do programa do computador).

Tudo aqui é assíncrono e roda no mesmo loop do Flet, sem threads: o Telethon precisa ser
usado sempre no loop em que foi conectado.
"""
import asyncio
import json
import os
from datetime import datetime

from config import LOGIN_FILE, SESSION_FILE, RATE_LIMIT_DELAY
from utils.group_manager import GroupManager


# =============================================================================
# CREDENCIAIS SALVAS (API ID, API Hash e telefone)
# =============================================================================

def carregar_login():
    """Retorna (api_id, api_hash, telefone) salvos, com None/"" no que faltar"""
    try:
        with open(LOGIN_FILE, "r", encoding="utf-8") as f:
            dados = json.load(f)
        if isinstance(dados, dict):
            return (str(dados.get("api_id") or ""), str(dados.get("api_hash") or ""),
                    str(dados.get("telefone") or ""))
    except FileNotFoundError:
        pass
    except (OSError, ValueError) as e:
        print(f"⚠️ Não foi possível ler {LOGIN_FILE}: {e}")
    return "", "", ""


def salvar_login(api_id, api_hash, telefone):
    try:
        os.makedirs(os.path.dirname(LOGIN_FILE), exist_ok=True)
        with open(LOGIN_FILE, "w", encoding="utf-8") as f:
            json.dump({"api_id": str(api_id), "api_hash": api_hash, "telefone": telefone}, f)
        return True
    except OSError as e:
        print(f"⚠️ Erro ao salvar login: {e}")
        return False


# =============================================================================
# CONEXÃO E LOGIN
# =============================================================================

class ServicoTelegram:
    """Conexão e autenticação com o Telegram (equivalente ao TelegramClientManager do computador)"""

    def __init__(self):
        self.client = None
        self.api_id = None
        self.api_hash = None
        self.telefone = None

    async def conectar(self, api_id, api_hash):
        from telethon import TelegramClient

        self.api_id = int(api_id)
        self.api_hash = str(api_hash)
        if not self.client:
            os.makedirs(os.path.dirname(SESSION_FILE), exist_ok=True)
            self.client = TelegramClient(SESSION_FILE, self.api_id, self.api_hash)
        if not self.client.is_connected():
            await self.client.connect()

    async def esta_autorizado(self):
        return bool(self.client) and await self.client.is_user_authorized()

    async def enviar_codigo(self, telefone):
        self.telefone = telefone
        await self.client.send_code_request(telefone)
        return True

    async def fazer_login(self, codigo):
        """Retorna (sucesso, requer_2fa, mensagem)"""
        from telethon.errors import SessionPasswordNeededError

        if not self.telefone:
            return False, False, "Erro: telefone não foi definido. Envie o código primeiro."
        try:
            await self.client.sign_in(self.telefone, codigo)
            return True, False, "Login realizado com sucesso 🎉"
        except SessionPasswordNeededError:
            return False, True, "Conta com 2FA — digite a senha"
        except Exception as e:
            return False, False, f"Erro ao fazer login: {e}"

    async def fazer_login_2fa(self, senha):
        """Retorna (sucesso, mensagem)"""
        try:
            await self.client.sign_in(password=senha)
            return True, "Login realizado com sucesso 🎉"
        except Exception as e:
            return False, f"Senha incorreta: {e}"

    async def info_usuario(self):
        """Texto do usuário conectado: nome e telefone (ou @usuário)"""
        me = await self.client.get_me()
        if not me:
            return ""
        nome = f"{me.first_name or ''} {me.last_name or ''}".strip()
        if me.phone:
            return f"👤 {nome} • 📱 +{me.phone}"
        if me.username:
            return f"👤 {nome} • @{me.username}"
        return f"👤 {nome}"

    async def sair(self):
        """Logout: desconecta e apaga a sessão e o login salvos (igual ao computador)"""
        if self.client:
            try:
                await asyncio.wait_for(self.client.disconnect(), timeout=5)
            except Exception as e:
                print(f"⚠️ Erro ao desconectar: {e}")
        for caminho in (SESSION_FILE + ".session", LOGIN_FILE):
            try:
                os.remove(caminho)
            except FileNotFoundError:
                pass
            except OSError as e:
                print(f"⚠️ Erro ao remover {caminho}: {e}")
        self.client = None

    async def carregar_grupos(self):
        """Carrega os grupos do Telegram (mesmas regras do computador)"""
        client = self.client
        if not client.is_connected():
            await client.connect()
        if not await client.is_user_authorized():
            raise Exception("Cliente não está autorizado. Faça login novamente.")

        dialogs = await client.get_dialogs(limit=500)
        grupos = [d for d in dialogs if d.is_group]

        # Ignorar grupos dos quais o usuário saiu (ou foi removido) mas que ficaram no histórico
        grupos = [d for d in grupos if GroupManager.ainda_participa(d)]

        # FILTRO FIXO: só grupos com estas palavras no nome
        palavras = ("administrativo", "pedagógico", "pedagogico", "estrategia", "estratégia",
                    "redação", "redacao", "português", "portugues")
        grupos_filtrados = [d for d in grupos if any(p in (d.name or "").lower() for p in palavras)]

        processados = [GroupManager.processar_grupo(d) for d in grupos_filtrados]
        processados, _removidos = GroupManager.remover_duplicados(processados)

        # Data da última mensagem de cada grupo (usada para ordenar a lista)
        datas = {}
        for d in grupos_filtrados:
            ts = d.date.timestamp() if getattr(d, 'date', None) else 0
            datas[d.id] = ts
            id_entidade = getattr(d.entity, 'id', None)
            if id_entidade is not None:
                datas.setdefault(id_entidade, ts)
        for g in processados:
            id_entidade = getattr(g.get('entity'), 'id', None)
            g['ultima_msg_ts'] = datas.get(g.get('id'), datas.get(id_entidade, 0))

        return processados


# =============================================================================
# ENVIO
# =============================================================================

def _eh_flood(erro):
    return type(erro).__name__ == "FloodWaitError"


async def enviar_mensagem(client, entity, mensagem, imagens, data_agendada=None, cache=None):
    """
    Envia (ou agenda) uma mensagem, com ou sem imagens. Usada pelo disparo e pelo teste.
    Retorna a lista de IDs das mensagens criadas (álbum gera vários).

    cache: dict opcional compartilhado entre os envios de um disparo. Depois do primeiro envio
    com imagens, as próximas vão por referência à mídia que já está no Telegram, sem subir o
    arquivo de novo (no celular a criptografia do upload é lenta). Se a referência falhar,
    cai no envio normal pelo arquivo.
    """
    if not imagens:
        resultado = await client.send_message(entity, mensagem, schedule=data_agendada)
    else:
        legenda = mensagem if mensagem else None
        resultado = None

        midia = cache.get("midia") if cache is not None else None
        if midia:
            try:
                resultado = await client.send_file(
                    entity, midia[0] if len(midia) == 1 else midia,
                    caption=legenda, schedule=data_agendada
                )
            except Exception as e:
                if _eh_flood(e):
                    raise
                print(f"⚠️ Envio por referência falhou ({e}); enviando pelo arquivo")
                cache["midia"] = None
                cache["desativado"] = True  # não tenta de novo neste disparo

        if resultado is None:
            # Uma imagem: mensagem vira legenda. Várias: álbum, legenda na primeira mídia
            arquivos = imagens[0] if len(imagens) == 1 else imagens
            resultado = await client.send_file(
                entity, arquivos, caption=legenda, schedule=data_agendada
            )

        mensagens = resultado if isinstance(resultado, (list, tuple)) else [resultado]
        if cache is not None and not cache.get("midia") and not cache.get("desativado"):
            midias = [m.media for m in mensagens if getattr(m, "media", None)]
            if len(midias) == len(imagens):
                cache["midia"] = midias

    mensagens = resultado if isinstance(resultado, (list, tuple)) else [resultado]
    return [m.id for m in mensagens if getattr(m, 'id', None) is not None]


async def enviar_teste(client, mensagem, imagens):
    """Envia para as "Mensagens Salvas" do próprio usuário ('me')"""
    await enviar_mensagem(client, 'me', mensagem, imagens)


class Disparo:
    """Disparo de mensagens com pausa e cancelamento (equivalente ao DisparoGruposThread)"""

    def __init__(self, client, grupos, mensagem_template, schedule_dates=None, imagens=None,
                 datas_por_grupo=None, atraso=RATE_LIMIT_DELAY,
                 ao_progresso=None, ao_resultado=None):
        self.client = client
        self.grupos = grupos
        self.mensagem_template = mensagem_template
        # Datas (UTC) para agendar no Telegram. [None] = envio imediato.
        # Mais de uma data = mensagem repetida (uma mensagem agendada por data)
        self.schedule_dates = list(schedule_dates) if schedule_dates else [None]
        # Datas específicas de alguns grupos {grupo_id: [datas]}; usado no reenvio
        self.datas_por_grupo = datas_por_grupo or {}
        self.imagens = imagens or []
        self.atraso = atraso
        self.ao_progresso = ao_progresso or (lambda atual, total: None)
        self.ao_resultado = ao_resultado or (lambda nome, aluno, ok, erro: None)
        self.pausado = False
        self.cancelado = False
        # IDs das mensagens enviadas/agendadas, por grupo: {"grupo_id", "grupo_nome", "ids"}
        self.registro = []
        # Grupos com erro: {"grupo", "datas" (que faltaram), "erro"}
        self.falhas = []
        # Grupos (e datas) que o cancelamento deixou sem enviar
        self.pendentes = []
        self._cache_midia = {}

    def pausar(self):
        self.pausado = True

    def retomar(self):
        self.pausado = False

    def cancelar(self):
        self.cancelado = True
        self.pausado = False  # despausa se estiver pausado

    def _datas_do_grupo(self, grupo):
        return self.datas_por_grupo.get(grupo['id'], self.schedule_dates)

    async def executar(self):
        """Envia para todos os grupos (uma mensagem por data agendada)"""
        total = sum(len(self._datas_do_grupo(g)) for g in self.grupos)  # progresso conta mensagens
        feitos = 0

        for indice, grupo in enumerate(self.grupos):
            if self.cancelado:
                for restante in self.grupos[indice:]:
                    self.pendentes.append({"grupo": restante, "datas": self._datas_do_grupo(restante),
                                           "erro": "cancelado antes do envio"})
                break

            datas = self._datas_do_grupo(grupo)
            por_grupo = len(datas)

            nome_aluno = grupo.get('nome_aluno', '')
            mensagem = GroupManager.personalizar_mensagem_grupo(self.mensagem_template, nome_aluno)

            erro = None
            datas_faltantes = []
            enviados = 0
            ids_grupo = []

            for k, data in enumerate(datas, 1):
                if self.cancelado:
                    break

                while self.pausado:  # aguarda enquanto estiver pausado
                    await asyncio.sleep(0.5)

                try:
                    ids_grupo.extend(await enviar_mensagem(
                        self.client, grupo['entity'], mensagem, self.imagens, data, self._cache_midia
                    ))
                except Exception as e:
                    erro = f"envio {k}/{por_grupo}: {e}" if por_grupo > 1 else (str(e) or type(e).__name__)
                    datas_faltantes = datas[k - 1:]  # a que falhou e as seguintes
                    feitos += por_grupo - k + 1  # as datas restantes deste grupo são puladas
                    self.ao_progresso(feitos, total)
                    break

                enviados += 1
                feitos += 1
                self.ao_progresso(feitos, total)

                if feitos < total and not self.cancelado:
                    await asyncio.sleep(self.atraso)

            # Depois de um erro, respeita o intervalo antes do próximo grupo
            if erro and feitos < total and not self.cancelado:
                await asyncio.sleep(self.atraso)

            # Cancelado no meio das datas deste grupo: o que faltou fica pendente
            if self.cancelado and not erro and enviados < por_grupo:
                self.pendentes.append({"grupo": grupo, "datas": datas[enviados:],
                                       "erro": "cancelado antes do envio"})

            # Guarda os IDs (mesmo de envio parcial ou cancelado) para poder apagar depois
            if ids_grupo:
                self.registro.append({"grupo_id": grupo['id'], "grupo_nome": grupo['nome'], "ids": ids_grupo})

            if erro:
                self.falhas.append({"grupo": grupo, "datas": datas_faltantes, "erro": erro})
                self.ao_resultado(grupo['nome'], nome_aluno, False, erro)
            elif enviados == por_grupo:
                self.ao_resultado(grupo['nome'], nome_aluno, True, "")


# =============================================================================
# APAGAR E EDITAR O ÚLTIMO DISPARO
# =============================================================================

async def apagar_envios(client, envios, agendado, entidades, ao_progresso=None):
    """Apaga (para todos) as mensagens de um disparo, ou cancela os agendamentos.
    Retorna (ids dos grupos concluídos, erros em texto)."""
    from telethon import functions
    from telethon.errors import FloodWaitError

    apagados, erros = [], []
    total = len(envios)

    for i, envio in enumerate(envios, 1):
        try:
            entity = entidades.get(envio['grupo_id'])
            if entity is None:
                entity = await client.get_entity(envio['grupo_id'])

            for tentativa in range(2):  # uma nova tentativa se o Telegram pedir para esperar
                try:
                    if agendado:
                        await client(functions.messages.DeleteScheduledMessagesRequest(
                            peer=entity, id=envio['ids']))
                    else:
                        await client.delete_messages(entity, envio['ids'], revoke=True)
                    break
                except FloodWaitError as e:
                    if tentativa == 1:
                        raise
                    await asyncio.sleep(e.seconds + 1)

            apagados.append(envio['grupo_id'])
        except Exception as e:
            erros.append(f"{envio['grupo_nome']}: {e}")

        if ao_progresso:
            ao_progresso(i, total)
        if i < total:
            await asyncio.sleep(0.5)

    return apagados, erros


async def editar_envios(client, envios, agendado, entidades, template, alunos, n_imagens,
                        datas, ao_progresso=None, atraso=RATE_LIMIT_DELAY):
    """
    Edita o texto (ou a legenda das imagens) das mensagens de um disparo.
    Com imagens, só a 1ª mídia de cada envio tem a legenda; sem imagens, cada ID é uma mensagem.
    Editar mensagem agendada exige a data dela (datas: ISO em UTC, uma por envio).
    Mensagem que já está com o texto novo conta como feita.
    Retorna (ids dos grupos editados, erros em texto).
    """
    from telethon.errors import FloodWaitError, MessageNotModifiedError

    bloco = max(1, n_imagens)
    datas_dt = [datetime.fromisoformat(d) for d in datas] if datas else []
    editados, erros = [], []
    total = len(envios)

    for i, envio in enumerate(envios, 1):
        try:
            entity = entidades.get(envio['grupo_id'])
            if entity is None:
                entity = await client.get_entity(envio['grupo_id'])
            texto = GroupManager.personalizar_mensagem_grupo(template, alunos.get(envio['grupo_id']) or '')

            ids = envio['ids']
            for k in range(0, len(ids), bloco):
                data = None
                if agendado:
                    indice = k // bloco
                    if indice >= len(datas_dt):
                        raise RuntimeError("data do agendamento desconhecida")
                    data = datas_dt[indice]

                for tentativa in range(2):
                    try:
                        await client.edit_message(entity, ids[k], texto, schedule=data)
                        break
                    except MessageNotModifiedError:
                        break
                    except FloodWaitError as e:
                        if tentativa == 1:
                            raise
                        await asyncio.sleep(e.seconds + 1)

            editados.append(envio['grupo_id'])
        except Exception as e:
            erros.append(f"{envio['grupo_nome']}: {str(e) or type(e).__name__}")

        if ao_progresso:
            ao_progresso(i, total)
        if i < total:
            await asyncio.sleep(atraso)

    return editados, erros

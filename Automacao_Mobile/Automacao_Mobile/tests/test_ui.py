"""
Teste da interface com uma página simulada (não abre janela).
Rodar: PYTHONPATH=<pasta do flet 1.1.4> python tests/test_ui.py
"""
import asyncio, os, sys, tempfile
os.environ["FLET_APP_STORAGE_DATA"] = tempfile.mkdtemp()
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import flet as ft
from datetime import datetime, time, timedelta

ok = 0
def check(c, m):
    global ok
    assert c, "FALHOU: " + m
    ok += 1; print("  ✓", m, flush=True)

class FakePage:
    def __init__(s, w, h):
        s.width, s.height = w, h; s.controls = []; s.dialogs = []; s.updates = 0; s.services = []
    def clean(s): s.controls = []
    def add(s, *c): s.controls += list(c)
    def update(s): s.updates += 1
    def show_dialog(s, d): s.dialogs.append(d)
    def pop_dialog(s): return s.dialogs.pop() if s.dialogs else None
    def run_task(s, fn, *a): return asyncio.get_event_loop().create_task(fn(*a))

def percorrer(c, achados=None):
    achados = [] if achados is None else achados
    achados.append(c)
    for nome in ("controls", "actions", "segments", "destinations", "items"):
        for f in (getattr(c, nome, None) or []):
            percorrer(f, achados)
    for nome in ("content", "leading"):
        f = getattr(c, nome, None)
        if isinstance(f, ft.Control): percorrer(f, achados)
    return achados

class Ev:
    def __init__(s, value=None, selected=None, selection=None, selected_index=None):
        s.control = type("C", (), {"value": value, "selected": selected, "selected_index": selected_index})()
        s.selection = selection

from nucleo import servico, agendamento
from ui import componentes as C
from ui.app import App
from ui.principal import PrincipalTela
from ui.login import LoginTela, telefone_valido
from utils import preferencias
from nucleo.estado import ABA_MARCADOS, ABA_NAO_MARCADOS

# ---- Telegram simulado
class Msg:
    def __init__(s, i, media=None): s.id = i; s.media = media
class Cli:
    def __init__(s, ruins=()): s.n = 100; s.msgs = []; s.edits = []; s.dels = []; s.ruins = set(ruins)
    async def send_message(s, ent, texto, schedule=None):
        if ent in s.ruins: raise RuntimeError("sem permissão")
        s.n += 1; s.msgs.append((ent, texto, schedule)); return Msg(s.n)
    async def send_file(s, ent, arq, caption=None, schedule=None):
        s.n += 1; s.msgs.append((ent, caption, schedule)); return Msg(s.n, media="M")
    async def edit_message(s, ent, mid, texto, schedule=None): s.edits.append((ent, mid, texto, schedule))
    async def delete_messages(s, ent, ids, revoke=True): s.dels.append((ent, ids))
    async def get_entity(s, i): return i
class Srv:
    def __init__(s, cli): s.client = cli
    async def carregar_grupos(s): return GRUPOS
    async def info_usuario(s): return "👤 Teste • 📱 +5519999999999"
    async def sair(s): s.client = None

GRUPOS = [
    {"id": 1, "nome": "Grupo Ana [AE] - Pedagógico 2026", "entity": 1, "nome_aluno": "Ana", "tipo": "Pedagógico", "modalidade": "AE", "ultima_msg_ts": 300},
    {"id": 2, "nome": "Grupo Bia [AR] - Administrativo 2026", "entity": 2, "nome_aluno": "Bia", "tipo": "Administrativo", "modalidade": "AR", "ultima_msg_ts": 200},
    {"id": 3, "nome": "Grupo Caio [AE + AR] - Pedagógico 2025", "entity": 3, "nome_aluno": "Caio", "tipo": "Pedagógico", "modalidade": "AE + AR", "ultima_msg_ts": 100},
    {"id": 4, "nome": "Grupo", "entity": 4, "nome_aluno": "", "tipo": "Outro", "modalidade": "Outro", "ultima_msg_ts": 0},
]

# respostas automáticas dos diálogos
RESPOSTAS = {"confirmar": True, "texto": None, "novo_texto": None}
avisos = []
async def f_confirmar(page, t, tx, **k): avisos.append(("confirmar", t, tx)); return RESPOSTAS["confirmar"]
async def f_aviso(page, t, tx): avisos.append(("aviso", t, tx))
async def f_pedir(page, t, r, valor=""): return RESPOSTAS["texto"]
ORIG_CONFIRMAR = C.confirmar
C.confirmar, C.aviso, C.pedir_texto = f_confirmar, f_aviso, f_pedir

async def esperar(tela, ate=5):
    for _ in range(int(ate * 50)):
        if tela.ocupado is None: return
        await asyncio.sleep(0.02)
    raise AssertionError("disparo não terminou")

async def principal():
    # ---------- construir as duas disposições
    cli = Cli(); app = App(FakePage(360, 800)); app.srv = Srv(cli)
    t = PrincipalTela(app); app.principal = t; app.tela = "principal"
    app.estado.receber_grupos(GRUPOS); t.carregando = False
    t.mostrar()
    check(t.paisagem is False and len(percorrer(app.page.controls[0])) > 60, "retrato monta")
    check(sum(1 for c in percorrer(t.lista) if isinstance(c, ft.Checkbox)) == 4, "4 linhas de grupos")
    check(t.lbl_contagem.value == "📊 4 grupos disponíveis", "contagem")
    app.page.width, app.page.height = 800, 360
    app.ao_redimensionar(None)
    check(t.paisagem is True and t.nav if hasattr(t, "nav") else True, "girou para paisagem")
    check(any(isinstance(c, ft.Checkbox) and c.label == "Lembrar seleção e filtros" for c in percorrer(app.page.controls[0])), "paisagem mostra checkbox lembrar")
    app.page.width, app.page.height = 360, 800
    app.ao_redimensionar(None); check(t.paisagem is False, "voltou a retrato")

    # ---------- abas do retrato
    t.ao_trocar_aba_retrato(Ev(selected_index=2)); check([c.visible for c in t.conteudos_retrato] == [False, False, True], "aba disparo")
    t.ao_trocar_aba_retrato(Ev(selected_index=0))

    # ---------- filtros
    t.ao_tipo(Ev("Pedagógico")); check("2 de 4" in t.lbl_contagem.value, "filtro tipo")
    t.ao_modalidade(Ev("AE")); check("Mostrando 2 de 4" in t.lbl_contagem.value, "AE inclui AE+AR")
    t.ao_ano(Ev("2026")); check("1 de 4" in t.lbl_contagem.value, "filtro ano")
    t.ao_tipo(Ev("Todos")); t.ao_modalidade(Ev("Todos")); t.ao_ano(Ev("Todos"))
    t.ao_nome(Ev("bia")); await asyncio.sleep(0.5); check(len(app.estado.grupos_filtrados) == 1, "busca por nome com atraso")
    t.ao_nome(Ev("")); await asyncio.sleep(0.5)
    t.ao_ordenar(Ev("2")); check(app.estado.grupos_da_aba_atual()[0]["nome_aluno"] == "Ana", "ordem aluno A-Z")

    # ---------- seleção: toque na linha, abas, selecionar/desmarcar todos
    linhas = [c for c in t.lista.controls if c is not t.aviso_lista]
    linhas[0].on_click(None); check(1 in app.estado.ids_selecionados, "tocar na linha marca")
    check("Marcados (1)" in t.segmentos[1].label.value, "título da aba marcados")
    t.ao_trocar_aba(Ev(selected=["1"])); check(app.estado.aba == ABA_MARCADOS and len(t.lista.controls) == 2, "aba marcados")
    linha = t.lista.controls[1]; linha.on_click(None)
    check(linha.visible is False and t.aviso_lista.visible, "desmarcar na aba Marcados esconde e mostra aviso")
    t.ao_trocar_aba(Ev(selected=["0"])); t.selecionar_todos(); check(len(app.estado.ids_selecionados) == 4, "selecionar todos")
    t.desmarcar_todos(); check(not app.estado.ids_selecionados, "desmarcar todos")
    check(t.lbl_resumo.value.startswith("❌"), "resumo sem seleção")

    # ---------- lembrar seleção e filtros
    t.ao_lembrar(Ev(True)); app.estado.alternar_grupo(2, True); t.ao_nome(Ev("")); t.salvar_agora()
    check(preferencias.carregar()["grupos_selecionados"] == [2], "seleção salva ao lembrar")
    t.ao_lembrar(Ev(False)); check(preferencias.carregar()["grupos_selecionados"] == [], "desligar limpa")
    app.estado.ids_selecionados.clear()

    # ---------- formatação e mensagem
    t.tf_msg.value = "Olá {nome}, tudo bem?"; t.ao_mudar_msg(Ev("Olá {nome}, tudo bem?"))
    class Sel: base_offset = 4; extent_offset = 10
    t.ao_mudar_selecao(Ev(selection=Sel())); await t.formatar("**")
    check(t.tf_msg.value == "Olá **{nome}**, tudo bem?" and t.texto_msg == t.tf_msg.value, "negrito na seleção")
    t.sel = (-1, -1); await t.formatar("__"); check(t.tf_msg.value.endswith("____"), "sem cursor: vai para o fim")
    t.tf_msg.value = "Olá {nome}, tudo bem?"; t.texto_msg = t.tf_msg.value

    # ---------- preview
    t.atualizar_preview(); check("Selecione pelo menos um grupo" in t.txt_preview.value, "preview sem grupo")
    app.estado.alternar_grupo(1, True); t.atualizar_preview()
    check(t.preview[0] == "ok" and "Olá Ana" in "".join(s.text for s in t.txt_preview.spans), "preview personalizado")
    t.tf_msg.value = "**forte** normal"; t.atualizar_preview()
    check(any(s.style.weight == ft.FontWeight.BOLD and s.text == "forte" for s in t.txt_preview.spans), "preview com negrito")
    t.tf_msg.value = "Olá {nome}, tudo bem?"

    # ---------- modelos
    RESPOSTAS["texto"] = "Lembrete"; await t.salvar_modelo()
    check([m["nome"] for m in app.estado.modelos] == ["Lembrete"] and t.modelo_sel == "0", "salvar modelo")
    t.tf_msg.value = "outro texto"
    RESPOSTAS["confirmar"] = False; await t.ao_escolher_modelo(Ev("0")); check(t.tf_msg.value == "outro texto", "recusar não troca o texto")
    RESPOSTAS["confirmar"] = True; await t.ao_escolher_modelo(Ev("0")); check(t.tf_msg.value == "Olá {nome}, tudo bem?", "usar modelo")
    await t.excluir_modelo(); check(app.estado.modelos == [] and t.modelo_sel == "-1", "excluir modelo")

    # ---------- teste para mim
    await t.enviar_teste(); check(cli.msgs[-1][0] == "me" and cli.msgs[-1][1] == "Olá Ana, tudo bem?", "teste vai para 'me' personalizado")

    # ---------- disparo imediato com falha em um grupo
    app.estado.alternar_grupo(2, True); app.estado.alternar_grupo(3, True)
    cli.ruins = {2}; avisos.clear(); cli.msgs.clear()
    await t.iniciar_disparo(); await esperar(t)
    check([m[0] for m in cli.msgs] == [1, 3], "enviou aos que não falharam")
    check(len(app.estado.falhas_ultimo) == 1 and t.btn_reenviar.visible, "botão reenviar aparece")
    check(any(a[0] == "aviso" and "Concluído com falhas" in a[1] for a in avisos), "aviso de falhas")
    ultimo = preferencias.carregar_ultimo_disparo()
    check(ultimo and ultimo["mensagem"] == "Olá {nome}, tudo bem?" and ultimo["agendado"] is False and not t.btn_editar.disabled, "registro guardou texto e liberou editar")

    # ---------- reenviar
    cli.ruins = set(); cli.msgs.clear()
    await t.reenviar_falhas(); await esperar(t)
    check([m[0] for m in cli.msgs] == [2] and not app.estado.falhas_ultimo and not t.btn_reenviar.visible, "reenvio só no que falhou")
    ultimo = preferencias.carregar_ultimo_disparo(); check(len(ultimo["envios"]) == 3, "registro somou o reenvio")

    # ---------- editar
    async def novo_texto(texto_atual, n_img, n_grupos): return "Novo texto {nome}"
    t._pedir_novo_texto = novo_texto
    await t.editar_ultimo_disparo()
    check(sorted((e[0], e[2]) for e in cli.edits) == [(1, "Novo texto Ana"), (2, "Novo texto Bia"), (3, "Novo texto Caio")], "editou personalizando")
    check(preferencias.carregar_ultimo_disparo()["mensagem"] == "Novo texto {nome}", "registro com texto novo")

    # ---------- apagar
    await t.apagar_ultimo_disparo()
    check(sorted(d[0] for d in cli.dels) == [1, 2, 3] and preferencias.carregar_ultimo_disparo() is None, "apagou e limpou o registro")
    check(t.btn_apagar.disabled and t.btn_editar.disabled, "botões desabilitados sem disparo")

    # ---------- agendamento
    t.ao_mudar_modo(Ev("agendar")); check(t.box_agenda.visible, "mostra agendamento")
    t.ao_mudar_repetir(Ev(True)); t.ao_mudar_dias(Ev("7"))
    t.ag_data = (agendamento.agora_local() + timedelta(days=1)).date(); t.ag_hora = time(18, 0); t.ag_final = t.ag_data + timedelta(days=14)
    t._sincronizar_agenda(); check("3 envio(s) por grupo" in t.lbl_repeticao.value, "resumo da repetição")
    cli.msgs.clear(); avisos.clear()
    await t.iniciar_disparo(); await esperar(t, 8)
    check(len(cli.msgs) == 9 and all(m[2] is not None and m[2].tzinfo is not None for m in cli.msgs), "9 envios agendados em UTC")
    u = preferencias.carregar_ultimo_disparo(); check(u["agendado"] and len(u["datas"]) == 3 and t.btn_apagar.content == "🗑 Cancelar agendamentos", "registro agendado")
    t.ag_data = (agendamento.agora_local() - timedelta(days=1)).date(); avisos.clear()
    await t.iniciar_disparo(); check(any("futuro" in a[2] for a in avisos), "recusa data passada")

    # ---------- pausar / cancelar
    t.ao_mudar_modo(Ev("agora")); app.estado.ids_selecionados |= {1, 2, 3}; cli.msgs.clear()
    await t.iniciar_disparo(); t.pausar_disparo(); check(t.pausado and t.btn_pausar.content == "▶ Retomar", "pausou")
    await asyncio.sleep(0.2); check(len(cli.msgs) <= 1, "pausa segura envios")
    await t.cancelar_disparo(); await esperar(t); check(len(cli.msgs) < 3, "cancelou")

    # ---------- configurar fuso
    RESPOSTAS["texto"] = "-4"; await t.configurar_fuso(); check(app.estado.prefs["fuso_horas"] == -4, "fuso salvo"); agendamento.definir_fuso(-3)
    print(f"principal OK — {ok} verificações")

async def login():
    check(telefone_valido("+5519999999999") and not telefone_valido("19999999999"), "telefone")
    app = App(FakePage(360, 800)); app.srv = servico.ServicoTelegram()
    tela = LoginTela(app); tela.mostrar("oi")
    check(len(percorrer(app.page.controls[0])) > 15, "login monta")
    tela.tf_api_id.value = "abc"; tela.tf_api_hash.value = "x"; tela.tf_telefone.value = "+5519999999999"
    await tela.iniciar_login(); check("só números" in tela.lbl_status.value, "api id inválido")
    tela.tf_api_id.value = "123"; tela.tf_telefone.value = "123"
    await tela.iniciar_login(); check("Telefone inválido" in tela.lbl_status.value, "telefone inválido")
    tela._etapa(2); check(tela.etapa_senha.visible and not tela.etapa_config.visible, "etapas")
    # diálogo real
    page = FakePage(360, 800)
    tarefa = asyncio.create_task(ORIG_CONFIRMAR(page, "T", "texto"))
    await asyncio.sleep(0.05); dlg = page.dialogs[-1]; dlg.actions[1].on_click(None)
    check(await tarefa is True and not page.dialogs, "diálogo confirmar")
    print(f"login/diálogos OK — {ok} verificações")

asyncio.run(login())
asyncio.run(principal())

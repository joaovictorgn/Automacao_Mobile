"""Testes da lógica sem interface. Rodar: python tests/test_nucleo.py"""
import asyncio, os, sys, tempfile, json
from datetime import datetime, date, timezone, timedelta

TMP = tempfile.mkdtemp()
os.environ["FLET_APP_STORAGE_DATA"] = TMP
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from telethon.errors import MessageNotModifiedError
from nucleo import servico, agendamento, estado as est, registro
from nucleo.formatacao import aplicar_formatacao, telegram_para_segmentos
from utils import preferencias

ok = 0
def check(cond, msg):
    global ok
    assert cond, "FALHOU: " + msg
    ok += 1

class Msg:
    def __init__(s, i, media=None): s.id = i; s.media = media
class Cli:
    def __init__(s, ruins=(), flood=False):
        s.n = 0; s.msgs = []; s.files = []; s.ruins = set(ruins); s.edits = []; s.dels = []; s.ref_falha = False
    async def send_message(s, ent, texto, schedule=None):
        if ent in s.ruins: raise RuntimeError("sem permissão")
        s.n += 1; s.msgs.append((ent, texto, schedule)); return Msg(s.n)
    async def send_file(s, ent, arquivos, caption=None, schedule=None):
        if ent in s.ruins: raise RuntimeError("sem permissão")
        lista0 = arquivos if isinstance(arquivos, list) else [arquivos]
        eh_ref = any(str(a).startswith("MEDIA") for a in lista0)
        if eh_ref and s.ref_falha: raise RuntimeError("referência inválida")
        s.files.append((ent, arquivos, caption, schedule, eh_ref))
        lista = arquivos if isinstance(arquivos, list) else [arquivos]
        saida = []
        for _ in lista:
            s.n += 1; saida.append(Msg(s.n, media=f"MEDIA{s.n}"))
        return saida if isinstance(arquivos, list) else saida[0]
    async def edit_message(s, ent, mid, texto, schedule=None):
        if ent in s.ruins: raise RuntimeError("EDIT_TIME_EXPIRED")
        s.edits.append((ent, mid, texto, schedule))
    async def delete_messages(s, ent, ids, revoke=True):
        if ent in s.ruins: raise RuntimeError("nope")
        s.dels.append((ent, ids))
    async def get_entity(s, i): return i

G = [{"id": i, "nome": f"G{i}", "entity": i, "nome_aluno": f"A{i}", "tipo": "Pedagógico", "modalidade": "AE", "ultima_msg_ts": i * 100} for i in range(1, 6)]
run = asyncio.run

# ---- Disparo imediato com falhas
async def t1():
    c = Cli(ruins=[2, 4]); prog = []; res = []
    d = servico.Disparo(c, G, "Oi {nome}", atraso=0, ao_progresso=lambda a, t: prog.append((a, t)), ao_resultado=lambda *a: res.append(a))
    await d.executar()
    check([x[1] for x in c.msgs] == ["Oi A1", "Oi A3", "Oi A5"], "personalização")
    check([f["grupo"]["id"] for f in d.falhas] == [2, 4], "falhas")
    check(prog[-1] == (5, 5), "progresso final")
    check([r[2] for r in res] == [True, False, True, False, True], "resultados")
    check([e["grupo_id"] for e in d.registro] == [1, 3, 5], "registro")
run(t1())

# ---- Reenvio cancelado mantém pendentes
async def t2():
    c = Cli(); d = servico.Disparo(c, G[:3], "x", atraso=0)
    orig = servico.enviar_mensagem
    async def e(*a, **k):
        r = await orig(*a, **k); d.cancelar(); return r
    servico.enviar_mensagem = e
    try: await d.executar()
    finally: servico.enviar_mensagem = orig
    check([p["grupo"]["id"] for p in d.pendentes] == [2, 3], "pendentes após cancelar")
run(t2())

# ---- Agendado, repetido: 2 datas por grupo, e falha na 2ª data do grupo 2
async def t3():
    d0 = datetime(2026, 12, 20, 18, tzinfo=timezone.utc); datas = [d0, d0 + timedelta(days=7)]
    class C2(Cli):
        async def send_message(s, ent, texto, schedule=None):
            if ent == 2 and schedule == datas[1]: raise RuntimeError("limite")
            return await super().send_message(ent, texto, schedule)
    c = C2(); d = servico.Disparo(c, G[:2], "x", schedule_dates=datas, atraso=0)
    await d.executar()
    check(len(c.msgs) == 3, "3 envios")
    f = d.falhas[0]; check(f["datas"] == [datas[1]] and "envio 2/2" in f["erro"], "falha só na 2ª data")
    check(d.registro[1]["ids"] == [3], "ids parciais guardados")
run(t3())

# ---- Imagens: 1ª vez por arquivo, depois por referência; fallback se a referência falhar
async def t4():
    c = Cli(); d = servico.Disparo(c, G[:3], "leg", imagens=["a.png", "b.png"], atraso=0)
    await d.executar()
    check([f[4] for f in c.files] == [False, True, True], "reuso de mídia")
    check(c.files[1][1] == ["MEDIA1", "MEDIA2"], "álbum por referência")
    c2 = Cli(); c2.ref_falha = True; d2 = servico.Disparo(c2, G[:3], "leg", imagens=["a.png"], atraso=0)
    await d2.executar()
    check(not d2.falhas and len(c2.files) == 3 and all(not f[4] for f in c2.files), "fallback quando a referência falha")
    check(len(d2.registro) == 3, "registro com fallback")
run(t4())

# ---- Pausa
async def t5():
    c = Cli(); d = servico.Disparo(c, G[:3], "x", atraso=0); d.pausar()
    tarefa = asyncio.create_task(d.executar()); await asyncio.sleep(0.2)
    check(c.n == 0, "nada enviado em pausa"); d.retomar(); await tarefa
    check(c.n == 3, "retomou")
run(t5())

# ---- Apagar
async def t6():
    c = Cli(ruins=[2]); envios = [{"grupo_id": i, "grupo_nome": f"G{i}", "ids": [i * 10]} for i in (1, 2, 3)]
    ok_, er = await servico.apagar_envios(c, envios, False, {i: i for i in (1, 2, 3)})
    check(ok_ == [1, 3] and len(er) == 1 and "G2" in er[0], "apagar com erro")
run(t6())

# ---- Editar (texto, álbum, agendado, já editado)
async def t7():
    c = Cli(); r = await servico.editar_envios(c, [{"grupo_id": 1, "grupo_nome": "G1", "ids": [1, 2, 3, 4, 5, 6]}], False, {1: 1}, "Oi {nome}", {1: "Ana"}, 3, [], atraso=0)
    check([e[1] for e in c.edits] == [1, 4] and r[0] == [1], "álbum: só 1ª mídia de cada envio")
    d0 = datetime(2026, 12, 20, 18, tzinfo=timezone.utc); datas = [d0.isoformat(), (d0 + timedelta(days=7)).isoformat()]
    c = Cli(); r = await servico.editar_envios(c, [{"grupo_id": 1, "grupo_nome": "G1", "ids": [7, 8]}], True, {1: 1}, "x", {1: "Ana"}, 0, datas, atraso=0)
    check([(e[1], e[3].day) for e in c.edits] == [(7, 20), (8, 27)], "agendado: data de cada mensagem")
    c = Cli(); r = await servico.editar_envios(c, [{"grupo_id": 1, "grupo_nome": "G1", "ids": [7]}], True, {1: 1}, "x", {1: "Ana"}, 0, [], atraso=0)
    check("data do agendamento desconhecida" in r[1][0], "agendado sem datas")
    class C3(Cli):
        async def edit_message(s, *a, **k): raise MessageNotModifiedError(None)
    r = await servico.editar_envios(C3(), [{"grupo_id": 1, "grupo_nome": "G1", "ids": [7]}], False, {1: 1}, "x", {1: "Ana"}, 0, [], atraso=0)
    check(r[0] == [1] and not r[1], "NotModified conta como feito")
run(t7())

# ---- Registro do último disparo (+ reenvio soma ids e mantém texto original)
d0 = datetime(2026, 12, 20, 18, tzinfo=timezone.utc)
class FD: pass
fd = FD(); fd.registro = [{"grupo_id": 1, "grupo_nome": "G1", "ids": [5, 6]}]; fd.schedule_dates = [d0]
registro.registrar_ultimo_disparo(fd, {"mensagem": "Oi", "schedule_dates": [d0], "imagens": ["a", "b"]}, False)
u = preferencias.carregar_ultimo_disparo(); check(u["n_imagens"] == 2 and u["mensagem"] == "Oi" and u["agendado"] and len(u["datas"]) == 1, "registro grava extras")
fd.registro = [{"grupo_id": 1, "grupo_nome": "G1", "ids": [7]}, {"grupo_id": 9, "grupo_nome": "G9", "ids": [1]}]
registro.registrar_ultimo_disparo(fd, {"mensagem": "OUTRO", "schedule_dates": [d0], "imagens": []}, True)
u = preferencias.carregar_ultimo_disparo(); check(u["envios"][0]["ids"] == [5, 6, 7] and len(u["envios"]) == 2 and u["mensagem"] == "Oi", "reenvio soma e mantém")

# ---- Agendamento
a = agendamento
datas, er = a.calcular_datas_agendamento(datetime(2026, 12, 20, 18), True, 7, date(2027, 1, 10))
check([d.strftime("%d/%m") for d in datas] == ["20/12", "27/12", "03/01", "10/01"] and er is None, "repetição semanal")
check(a.calcular_datas_agendamento(datetime(2026, 12, 20, 18), True, 7, date(2026, 12, 1))[1] is not None, "data final anterior")
check(a.calcular_datas_agendamento(datetime(2026, 12, 20, 18), True, 1, date(2027, 12, 20))[1] is not None, "mais de 100 envios")
a.definir_fuso(-3)
check(a.local_para_utc(datetime(2026, 12, 20, 18)).hour == 21, "UTC-3 -> UTC")
check(a.timestamp_para_texto(datetime(2026, 12, 20, 21, tzinfo=timezone.utc).timestamp()) == "20/12/26 18:00", "exibição no fuso")

# ---- Estado
def novo_estado(): return est.Estado()
e = novo_estado(); e.prefs["manter_grupos_selecionados"] = True
G2 = G + [{"id": 6, "nome": "Ana Bia 2026 [AR] Administrativo", "entity": 6, "nome_aluno": "Bia", "tipo": "Administrativo", "modalidade": "AR", "ultima_msg_ts": 0}]
e.receber_grupos(G2)
check(e.anos == ["2026"] and len(e.grupos_filtrados) == 6, "anos e filtro")
e.filtro_tipo = "Administrativo"; e.aplicar_filtros(); check([g["id"] for g in e.grupos_filtrados] == [6], "filtro tipo")
e.filtro_tipo = "Todos"; e.filtro_modalidade = "AE"; e.aplicar_filtros(); check(len(e.grupos_filtrados) == 5, "filtro modalidade")
e.filtro_modalidade = "Todos"; e.aplicar_filtros()
e.ordenacao = est.ORDEM_RECENTE; check([g["id"] for g in e.grupos_da_aba_atual()] == [5, 4, 3, 2, 1, 6], "ordem recente, sem data no fim")
e.ordenacao = est.ORDEM_ALUNO; check([g["nome_aluno"] for g in e.grupos_da_aba_atual()] == ["A1", "A2", "A3", "A4", "A5", "Bia"], "ordem aluno")
check(e.alternar_grupos_visiveis(True) == 6 and len(e.ids_selecionados) == 6, "selecionar todos")
e.aba = est.ABA_NAO_MARCADOS; check(e.grupos_da_aba_atual() == [] and e.texto_lista_vazia().startswith("Não há"), "aba não marcados vazia")
e.alternar_grupo(1, False); e.filtro_nome = "zzz"; e.aplicar_filtros(); e.aba = est.ABA_MARCADOS
check(len(e.grupos_da_aba_atual()) == 5 and not e.grupo_passa_filtro_atual(G2[1]), "marcados fora do filtro aparecem")
check(e.titulos_abas()[1] == "Marcados (5)", "título aba")
check("Mostrando 0 de 6" in e.texto_contagem(), "contagem")
# persistir e restaurar filtros/seleção/ano
e.filtro_nome = "ana"; e.filtro_ano = "2026"; e.ordenacao = est.ORDEM_ALUNO_DESC; e.filtro_tipo = "Administrativo"
check(e.salvar_preferencias("rascunho!") is None, "salvar prefs")
e2 = novo_estado()
check(e2.ids_selecionados == {2, 3, 4, 5, 6} and e2.filtro_nome == "ana" and e2.filtro_tipo == "Administrativo" and e2.ordenacao == est.ORDEM_ALUNO_DESC, "restaurar")
check(e2.prefs["rascunho_mensagem"] == "rascunho!", "rascunho")
check(e2.coletar_filtros()["ano"] == "2026", "ano pendente é preservado antes de carregar")
e2.receber_grupos(G2); check(e2.filtro_ano == "2026" and e2.ano_pendente is None, "ano aplicado depois de carregar")
# desligado: não lembra
e2.prefs["manter_grupos_selecionados"] = False; e2.salvar_preferencias("só rascunho")
e3 = novo_estado(); check(e3.ids_selecionados == set() and e3.filtro_nome == "" and e3.prefs["rascunho_mensagem"] == "só rascunho", "desligado")
# modelos
e3.salvar_modelo("Lembrete", "Olá {nome}"); e3.salvar_modelo("lembrete", "Novo"); e3.salvar_modelo("Aviso", "x")
check([m["nome"] for m in novo_estado().modelos] == ["Aviso", "Lembrete"] and novo_estado().modelos[1]["texto"] == "Novo", "modelos")
m = e3.modelo_por_nome("aviso"); e3.excluir_modelo(m); check(len(novo_estado().modelos) == 1, "excluir modelo")
# preferência do fuso
e3.prefs["fuso_horas"] = -4; e3.salvar_preferencias(""); check(novo_estado().prefs["fuso_horas"] == -4, "fuso salvo")
check(est.Estado().resumo_selecao()[1] is False, "resumo sem seleção")
print(f"OK — {ok} verificações")

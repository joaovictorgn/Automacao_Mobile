"""
Funções de texto sem dependência da interface (portadas do programa do computador).
"""
import re
import unicodedata


def chave_ordenacao_texto(texto):
    """Chave para ordem alfabética sem diferenciar maiúsculas nem acentos (Álvaro junto do A)"""
    sem_acento = unicodedata.normalize("NFKD", texto or "")
    return "".join(c for c in sem_acento if not unicodedata.combining(c)).casefold().strip()


# (letra do formato, expressão). Código vem primeiro: por dentro dele nada é formatado.
_PADROES = [
    ("m", re.compile(r"(```|`)(.+?)\1", re.DOTALL)),
    ("b", re.compile(r"\*\*(.+?)\*\*", re.DOTALL)),
    ("i", re.compile(r"__(.+?)__", re.DOTALL)),
    ("s", re.compile(r"~~(.+?)~~", re.DOTALL)),
]


def telegram_para_segmentos(texto, _formatos=frozenset()):
    """
    Divide o texto na formatação que o Telegram aplica ao enviar (Markdown do Telethon):
    **negrito**  __itálico__  ~~tachado~~  `mono`  ```mono```
    Retorna [(trecho, {formatos})], formatos entre "b", "i", "s", "m".
    O conteúdo de código não recebe outras formatações, como no Telegram.
    """
    melhor = None
    for chave, regex in _PADROES:
        achado = regex.search(texto)
        if achado and (melhor is None or achado.start() < melhor[1].start()):
            melhor = (chave, achado)

    if melhor is None:
        return [(texto, _formatos)] if texto else []

    chave, achado = melhor
    novos = _formatos | {chave}
    if chave == "m":
        miolo = [(achado.group(2), novos)]
    else:
        miolo = telegram_para_segmentos(achado.group(1), novos)

    return (telegram_para_segmentos(texto[:achado.start()], _formatos)
            + miolo
            + telegram_para_segmentos(texto[achado.end():], _formatos))


def aplicar_formatacao(texto, inicio, fim, marcador):
    """
    Coloca o marcador ao redor do trecho selecionado (inicio:fim). Sem seleção, insere o par de
    marcadores com o cursor entre eles. Espaços nas pontas da seleção ficam fora dos marcadores
    (o Telegram não formata "** texto **").

    Retorna (novo_texto, novo_inicio, novo_fim): seleção/cursor depois da edição.
    """
    inicio = max(0, min(inicio, len(texto)))
    fim = max(0, min(fim, len(texto)))
    if inicio > fim:
        inicio, fim = fim, inicio

    selecionado = texto[inicio:fim]
    conteudo = selecionado.strip()

    if conteudo:
        antes = selecionado[:len(selecionado) - len(selecionado.lstrip())]
        depois = selecionado[len(selecionado.rstrip()):]
        novo = f"{texto[:inicio]}{antes}{marcador}{conteudo}{marcador}{depois}{texto[fim:]}"
        ini_sel = inicio + len(antes) + len(marcador)
        return novo, ini_sel, ini_sel + len(conteudo)

    novo = f"{texto[:inicio]}{marcador * 2}{texto[inicio:]}"
    cursor = inicio + len(marcador)
    return novo, cursor, cursor


def calcular_tempo_estimado(num_destinatarios, delay=1):
    """Tempo estimado de envio, formatado (igual ao MessageController do computador)"""
    segundos_totais = num_destinatarios * delay
    minutos = segundos_totais // 60
    segundos = segundos_totais % 60
    if minutos > 0:
        return f"{int(minutos)}min {int(segundos)}s"
    return f"{int(segundos)}s"

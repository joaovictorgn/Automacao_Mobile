"""
Datas dos disparos agendados (portado do programa do computador).

O Android nem sempre informa o fuso horário ao Python, então o fuso é uma configuração do app
(padrão UTC-3, Brasília) e todas as datas "locais" são calculadas com ele.
"""
from datetime import datetime, timedelta, timezone

from config import FUSO_PADRAO_HORAS

LIMITE_AGENDADAS_POR_GRUPO = 100  # limite do Telegram de mensagens agendadas por conversa

_fuso_horas = FUSO_PADRAO_HORAS


def definir_fuso(horas):
    global _fuso_horas
    _fuso_horas = horas


def fuso():
    return timezone(timedelta(hours=_fuso_horas))


def agora_local():
    """Data/hora atual no fuso do app, sem tzinfo (o mesmo formato das datas escolhidas na tela)"""
    return datetime.now(fuso()).replace(tzinfo=None)


def timestamp_para_texto(ts):
    """Data da última mensagem do grupo, no fuso do app"""
    return datetime.fromtimestamp(ts, tz=fuso()).strftime("%d/%m/%y %H:%M")


def local_para_utc(data_local):
    """Data escolhida na tela (fuso do app) -> datetime em UTC, que é o que o Telegram recebe"""
    return data_local.replace(tzinfo=fuso()).astimezone(timezone.utc)


def calcular_datas_agendamento(primeira, repetir, dias, data_final):
    """
    Datas (horário local) dos envios agendados.
    Sem repetição: só a data escolhida. Com repetição: a cada X dias, no mesmo
    horário, enquanto a data do envio for menor ou igual à data final (Y).

    Args:
        primeira: datetime do primeiro envio
        repetir: True se repete
        dias: intervalo da repetição, em dias
        data_final: date da última data possível

    Returns:
        tuple: (lista de datetime, mensagem de erro ou None)
    """
    if not repetir:
        return [primeira], None

    if data_final < primeira.date():
        return [primeira], "A data final deve ser igual ou posterior à do primeiro envio."

    passo = timedelta(days=max(1, dias))
    datas = []
    atual = primeira
    while atual.date() <= data_final and len(datas) <= LIMITE_AGENDADAS_POR_GRUPO:
        datas.append(atual)
        atual += passo

    if len(datas) > LIMITE_AGENDADAS_POR_GRUPO:
        return datas, (f"O período gera mais de {LIMITE_AGENDADAS_POR_GRUPO} envios por grupo "
                       "(limite do Telegram). Aumente o intervalo ou antecipe a data final.")
    return datas, None


def formatar_datas_resumo(datas):
    """Lista curta das datas: 15/12, 22/12, 29/12 … 12/01"""
    curtas = [d.strftime("%d/%m") for d in datas]
    if len(curtas) <= 6:
        return ", ".join(curtas)
    return ", ".join(curtas[:3]) + " … " + ", ".join(curtas[-2:])

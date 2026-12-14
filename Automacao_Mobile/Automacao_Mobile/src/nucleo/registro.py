"""
Registro do último disparo (IDs das mensagens), para poder editar, apagar e reenviar depois.
Portado do programa do computador (registrar_ultimo_disparo e atualizar_botao_apagar).
"""
from datetime import datetime

from utils import preferencias
from nucleo.agendamento import agora_local


def registrar_ultimo_disparo(disparo, params, modo_reenvio):
    """
    Salva em ultimo_disparo.json os IDs do disparo que acabou de terminar.
    Se nada foi enviado, mantém o registro anterior.

    Reenvio aos que falharam: soma aos IDs do disparo original, para os botões de apagar e
    editar continuarem cobrindo o disparo inteiro.

    Args:
        disparo: objeto Disparo que terminou
        params: {"mensagem", "schedule_dates", "imagens"} do disparo (ou None)
        modo_reenvio: True se foi um reenvio aos que falharam

    Returns:
        str | None: mensagem de erro, se não conseguiu gravar
    """
    if not disparo or not disparo.registro:
        return None

    agendado = disparo.schedule_dates[0] is not None
    envios = disparo.registro
    data = agora_local().strftime("%d/%m/%Y %H:%M")

    # Dados para poder editar o disparo depois: texto original, nº de imagens e datas agendadas
    params = params or {}
    extras = {
        "mensagem": params.get("mensagem", ""),
        "n_imagens": len(params.get("imagens") or []),
        "datas": [d.isoformat() for d in (params.get("schedule_dates") or []) if d is not None],
    }

    if modo_reenvio:
        anterior = preferencias.carregar_ultimo_disparo()
        if anterior and bool(anterior.get("agendado")) == agendado:
            por_grupo = {e["grupo_id"]: e for e in anterior["envios"]}
            for novo in disparo.registro:
                existente = por_grupo.get(novo["grupo_id"])
                if existente:
                    existente["ids"].extend(novo["ids"])
                else:
                    anterior["envios"].append(novo)
            envios = anterior["envios"]
            data = anterior.get("data", data)
            extras = {k: anterior[k] for k in ("mensagem", "n_imagens", "datas") if k in anterior}

    try:
        preferencias.salvar_ultimo_disparo({
            "data": data,
            "agendado": agendado,
            "envios": envios,
            **extras,
        })
    except OSError as e:
        return str(e)
    return None

"""
Componentes visuais reutilizáveis (botões, cartões, caixas de diálogo) no estilo do programa
do computador: modo noturno com amarelo Estudita.
"""
import asyncio

import flet as ft

import tema as T


# =============================================================================
# ELEMENTOS
# =============================================================================

def titulo(texto, tamanho=26):
    """Título manuscrito (Caveat), como nas telas do computador"""
    return ft.Text(texto, size=tamanho, weight=ft.FontWeight.BOLD, color=T.AMARELO_FORTE,
                   font_family="Caveat")


def texto_apagado(texto, tamanho=12):
    return ft.Text(texto, size=tamanho, color=T.TEXTO_APAGADO)


def cartao(conteudo, padding=14, expand=None, visible=True):
    return ft.Container(
        content=conteudo, padding=ft.Padding.all(padding), bgcolor=T.CARD,
        border=ft.Border.all(1, T.BORDA), border_radius=ft.BorderRadius.all(12),
        expand=expand, visible=visible,
    )


def botao(texto, ao_clicar=None, tipo="suave", icone=None, altura=42, expand=False, visible=True,
          disabled=False):
    """
    Botão no estilo do app. tipo:
      "pri"    -> amarelo (ação principal)
      "suave"  -> cinza (secundário)
      "perigo" -> vermelho (apagar / cancelar / sair)
    """
    cores = {
        "pri": (T.AMARELO, T.FUNDO),
        "suave": (T.CARD_DESTAQUE, T.TEXTO),
        "perigo": (T.VERMELHO, "#ffffff"),
    }
    fundo, cor = cores[tipo]
    return ft.FilledButton(
        content=texto, icon=icone, on_click=ao_clicar, bgcolor=fundo, color=cor,
        height=altura, expand=expand, visible=visible, disabled=disabled,
        style=ft.ButtonStyle(shape=ft.RoundedRectangleBorder(radius=10)),
    )


def campo(label=None, valor="", dica=None, **kwargs):
    """Campo de texto no estilo do app"""
    return ft.TextField(
        label=label, value=valor, hint_text=dica,
        border_color=T.BORDA, focused_border_color=T.AMARELO,
        bgcolor=T.FUNDO, border_radius=10, **kwargs,
    )


def dropdown(label, opcoes, valor, ao_escolher, **kwargs):
    """Lista de escolha. opcoes: lista de (chave, texto)"""
    return ft.Dropdown(
        label=label, value=valor, dense=True, text_size=13,
        options=[ft.DropdownOption(key=k, text=t) for k, t in opcoes],
        on_select=ao_escolher, border_color=T.BORDA, focused_border_color=T.AMARELO,
        border_radius=10, **kwargs,
    )


# =============================================================================
# DIÁLOGOS (aguardáveis: "resposta = await confirmar(...)")
# =============================================================================

async def dialogo(page, titulo_texto, conteudo, botoes, validar=None):
    """
    Mostra uma caixa de diálogo e espera o clique em um botão.

    botoes: lista de (texto, valor, tipo) com tipo "pri", "perigo" ou "txt".
    validar: função opcional chamada antes de fechar com um botão "pri"; se devolver False, o
             diálogo continua aberto (ela mesma deve avisar o motivo).
    Retorna o valor do botão clicado (None se o diálogo for dispensado).
    """
    futuro = asyncio.get_running_loop().create_future()

    def resolver(valor):
        if not futuro.done():
            futuro.set_result(valor)

    def clicou(valor, tipo):
        if tipo == "pri" and validar is not None and validar() is False:
            return
        page.pop_dialog()
        resolver(valor)

    acoes = []
    for texto, valor, tipo in botoes:
        if tipo == "pri":
            acoes.append(ft.FilledButton(content=texto, bgcolor=T.AMARELO, color=T.FUNDO,
                                         on_click=lambda e, v=valor, t=tipo: clicou(v, t)))
        elif tipo == "perigo":
            acoes.append(ft.FilledButton(content=texto, bgcolor=T.VERMELHO, color="#ffffff",
                                         on_click=lambda e, v=valor, t=tipo: clicou(v, t)))
        else:
            acoes.append(ft.TextButton(content=texto, on_click=lambda e, v=valor, t=tipo: clicou(v, t)))

    dlg = ft.AlertDialog(
        modal=True, title=ft.Text(titulo_texto, weight=ft.FontWeight.BOLD),
        content=conteudo, actions=acoes, scrollable=True,
        bgcolor=T.CARD, on_dismiss=lambda e: resolver(None),
    )
    page.show_dialog(dlg)
    return await futuro


async def aviso(page, titulo_texto, texto):
    """Mensagem informativa com botão OK"""
    await dialogo(page, titulo_texto, ft.Text(texto, selectable=True), [("OK", True, "pri")])


async def confirmar(page, titulo_texto, texto, sim="Sim", nao="Não", perigo=False):
    """Pergunta Sim/Não. Retorna True se confirmou."""
    resposta = await dialogo(
        page, titulo_texto, ft.Text(texto, selectable=True),
        [(nao, False, "txt"), (sim, True, "perigo" if perigo else "pri")],
    )
    return resposta is True


async def pedir_texto(page, titulo_texto, rotulo, valor=""):
    """Pede uma linha de texto. Retorna o texto (ou None se cancelou)."""
    caixa = campo(label=rotulo, valor=valor, autofocus=True)
    resposta = await dialogo(
        page, titulo_texto, ft.Container(content=caixa, width=320),
        [("Cancelar", False, "txt"), ("OK", True, "pri")],
    )
    return (caixa.value or "").strip() if resposta else None


def aviso_rapido(page, texto):
    """Aviso curto no rodapé (some sozinho)"""
    page.show_dialog(ft.SnackBar(content=ft.Text(texto), duration=3000))

"""
Ponto de entrada do app Automação de Mensagens (Escola Estudita) para Android.
"""
import flet as ft

from ui.app import App


async def main(page: ft.Page):
    app = App(page)
    await app.iniciar()


if __name__ == "__main__":
    ft.run(main)

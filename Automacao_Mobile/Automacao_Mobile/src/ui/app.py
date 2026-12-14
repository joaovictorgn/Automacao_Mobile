"""
Coordenador do app: tema, login automático, troca entre login e tela principal e rotação da tela.
"""
import os

import flet as ft

import tema as T
from config import SESSION_FILE
from nucleo import agendamento, servico
from nucleo.estado import Estado
from ui.login import LoginTela
from ui.principal import PrincipalTela

TITULO = "Automação de Mensagens - Escola Estudita"


class App:
    def __init__(self, page: ft.Page):
        self.page = page
        self.estado = Estado()
        agendamento.definir_fuso(self.estado.prefs["fuso_horas"])
        self.srv = servico.ServicoTelegram()
        self.login = None
        self.principal = None
        self.tela = None  # "login" | "principal"

    def _configurar_pagina(self):
        page = self.page
        page.title = TITULO
        page.padding = 0
        page.spacing = 0
        page.bgcolor = T.FUNDO
        page.theme_mode = ft.ThemeMode.DARK
        page.fonts = {
            "Figtree": "fonts/Figtree-Regular.ttf",
            "Caveat": "fonts/Caveat-Bold.ttf",
        }
        tema = ft.Theme(color_scheme_seed=T.AMARELO, font_family="Figtree")
        page.theme = tema
        page.dark_theme = tema
        page.on_resize = self.ao_redimensionar
        page.on_app_lifecycle_state_change = self.ao_mudar_ciclo

    async def iniciar(self):
        self._configurar_pagina()
        self.login = LoginTela(self)

        api_id, api_hash, _telefone = servico.carregar_login()
        if api_id.isdigit() and api_hash and os.path.exists(SESSION_FILE + ".session"):
            # Já logou antes: entra direto, sem pedir código de novo
            self._mostrar_conectando()
            try:
                await self.srv.conectar(int(api_id), api_hash)
                if await self.srv.esta_autorizado():
                    await self.ao_logar()
                    return
            except Exception as ex:
                print(f"⚠️ Login automático falhou: {ex}")
                self.tela = "login"
                self.login.mostrar(f"Não foi possível conectar: {ex}")
                return
        self.tela = "login"
        self.login.mostrar()

    def _mostrar_conectando(self):
        self.page.clean()
        self.page.add(ft.SafeArea(expand=True, content=ft.Column(
            [ft.ProgressRing(color=T.AMARELO), ft.Text("Conectando ao Telegram...", color=T.TEXTO_2)],
            alignment=ft.MainAxisAlignment.CENTER, horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            expand=True, spacing=16)))
        self.page.update()

    async def ao_logar(self):
        """Login concluído: abre a tela principal e carrega usuário e grupos"""
        self.tela = "principal"
        self.principal = PrincipalTela(self)
        self.principal.mostrar()
        self.page.run_task(self.principal.carregar_usuario)
        self.page.run_task(self.principal.carregar_grupos)

    async def ao_sair(self):
        """Logout feito: volta ao login com a conta zerada"""
        self.srv = servico.ServicoTelegram()
        self.principal = None
        self.login = LoginTela(self)
        self.tela = "login"
        self.login.mostrar()

    def ao_redimensionar(self, e):
        """Girar o celular troca a disposição (paisagem = igual ao computador)"""
        if self.tela == "principal" and self.principal:
            if self.principal.eh_paisagem() != self.principal.paisagem:
                self.principal.mostrar()

    def ao_mudar_ciclo(self, e):
        """Ao sair do app (ou apagar a tela), grava as preferências na hora"""
        if self.tela == "principal" and self.principal and e.state in (
                ft.AppLifecycleState.PAUSE, ft.AppLifecycleState.HIDE,
                ft.AppLifecycleState.INACTIVE, ft.AppLifecycleState.DETACH):
            self.principal.salvar_agora()

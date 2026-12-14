"""
Tela de login: API ID/Hash + telefone -> código -> senha de duas etapas (se a conta tiver).
Mesmo fluxo do programa do computador.
"""
import re

import flet as ft

import tema as T
from nucleo import servico
from ui import componentes as C


def telefone_valido(telefone):
    """Começa com + e tem pelo menos 11 dígitos (mesma regra do MessageController do computador)"""
    limpo = re.sub(r'[^\d+]', '', telefone)
    return limpo.startswith('+') and len(limpo) >= 11


class LoginTela:
    def __init__(self, app):
        self.app = app
        self.page = app.page
        self.srv = app.srv

        api_id, api_hash, telefone = servico.carregar_login()

        self.tf_api_id = C.campo("API ID", api_id, keyboard_type=ft.KeyboardType.NUMBER)
        self.tf_api_hash = C.campo("API Hash", api_hash, password=True, can_reveal_password=True)
        self.tf_telefone = C.campo("Telefone (com +55 e DDD)", telefone, dica="+5519999999999",
                                   keyboard_type=ft.KeyboardType.PHONE)
        self.tf_codigo = C.campo("Código recebido no Telegram", keyboard_type=ft.KeyboardType.NUMBER,
                                 on_submit=self.confirmar_codigo)
        self.tf_senha = C.campo("Senha da verificação em duas etapas", password=True,
                                can_reveal_password=True, on_submit=self.confirmar_senha)

        self.lbl_status = ft.Text("", size=13, color=T.TEXTO_2, text_align=ft.TextAlign.CENTER)
        self.btn_entrar = C.botao("Entrar", self.iniciar_login, "pri", expand=True)
        self.btn_codigo = C.botao("Confirmar código", self.confirmar_codigo, "pri", expand=True)
        self.btn_senha = C.botao("Confirmar senha", self.confirmar_senha, "pri", expand=True)

        self.etapa_config = ft.Column([
            ft.Text("Informe os dados da sua conta do Telegram.", color=T.TEXTO_2),
            self.tf_api_id, self.tf_api_hash, self.tf_telefone,
            C.texto_apagado("O API ID e o API Hash são criados em my.telegram.org (API development tools)."),
            ft.Row([self.btn_entrar]),
        ], spacing=12)
        self.etapa_codigo = ft.Column([
            ft.Text("O Telegram enviou um código para o seu aplicativo (ou SMS).", color=T.TEXTO_2),
            self.tf_codigo, ft.Row([self.btn_codigo]),
        ], spacing=12, visible=False)
        self.etapa_senha = ft.Column([
            ft.Text("Esta conta tem verificação em duas etapas.", color=T.TEXTO_2),
            self.tf_senha, ft.Row([self.btn_senha]),
        ], spacing=12, visible=False)

        self.raiz = ft.SafeArea(
            expand=True,
            content=ft.Column(
                scroll=ft.ScrollMode.AUTO, expand=True,
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[ft.Container(
                    width=460, padding=ft.Padding.all(20),
                    content=ft.Column([
                        ft.Image(src="logo.png", height=70, fit=ft.BoxFit.CONTAIN),
                        C.titulo("Automação de Mensagens", 32),
                        C.cartao(ft.Column([self.etapa_config, self.etapa_codigo, self.etapa_senha,
                                            self.lbl_status], spacing=14), padding=18),
                    ], spacing=16, horizontal_alignment=ft.CrossAxisAlignment.CENTER),
                )],
            ),
        )

    def mostrar(self, mensagem=""):
        self.lbl_status.value = mensagem
        self.page.clean()
        self.page.add(self.raiz)
        self.page.update()

    def _status(self, texto, erro=False):
        self.lbl_status.value = texto
        self.lbl_status.color = T.ERRO_TEXTO if erro else T.TEXTO_2
        self.page.update()

    def _etapa(self, indice):
        self.etapa_config.visible = indice == 0
        self.etapa_codigo.visible = indice == 1
        self.etapa_senha.visible = indice == 2
        self.page.update()

    async def iniciar_login(self, e=None):
        api_id = (self.tf_api_id.value or "").strip()
        api_hash = (self.tf_api_hash.value or "").strip()
        telefone = (self.tf_telefone.value or "").strip()

        if not api_id or not api_hash or not telefone:
            self._status("Preencha API ID, API Hash e telefone.", erro=True)
            return
        if not api_id.isdigit():
            self._status("O API ID deve ter só números.", erro=True)
            return
        if not telefone_valido(telefone):
            self._status("Telefone inválido. Use o formato +5519999999999.", erro=True)
            return

        self.btn_entrar.disabled = True
        self._status("Conectando ao Telegram...")
        servico.salvar_login(api_id, api_hash, telefone)

        try:
            await self.srv.conectar(int(api_id), api_hash)
            if await self.srv.esta_autorizado():
                await self.app.ao_logar()
                return
            self._status(f"Enviando código para {telefone}...")
            await self.srv.enviar_codigo(telefone)
            self._status("Código enviado! Digite-o abaixo.")
            self._etapa(1)
        except Exception as ex:
            self._status(f"Erro: {ex}", erro=True)
        finally:
            self.btn_entrar.disabled = False
            self.page.update()

    async def confirmar_codigo(self, e=None):
        codigo = (self.tf_codigo.value or "").strip()
        if not codigo:
            return
        self.btn_codigo.disabled = True
        self._status("Verificando código...")
        try:
            sucesso, requer_2fa, msg = await self.srv.fazer_login(codigo)
            if sucesso:
                self._status(msg)
                await self.app.ao_logar()
            elif requer_2fa:
                self._status(msg)
                self._etapa(2)
            else:
                self._status(msg, erro=True)
        finally:
            self.btn_codigo.disabled = False
            self.page.update()

    async def confirmar_senha(self, e=None):
        senha = (self.tf_senha.value or "").strip()
        if not senha:
            return
        self.btn_senha.disabled = True
        self._status("Verificando senha...")
        try:
            sucesso, msg = await self.srv.fazer_login_2fa(senha)
            if sucesso:
                self._status(msg)
                await self.app.ao_logar()
            else:
                self._status(msg, erro=True)
        finally:
            self.btn_senha.disabled = False
            self.page.update()

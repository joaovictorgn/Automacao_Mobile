# Automação de Mensagens – Escola Estudita (Android)

App de celular com as mesmas funções do programa do computador:
login, grupos com filtros/ordenação/abas, mensagem com formatação, modelos, rascunho, imagens,
preview, teste para mim, disparo imediato ou agendado (com repetição), pausar/cancelar,
reenviar para os que falharam, editar e apagar o último disparo.

- **Celular em pé (retrato):** três abas embaixo — Grupos, Mensagem e Disparo.
- **Celular deitado (paisagem):** a mesma tela do computador, com grupos à esquerda e mensagem/disparo à direita.

Girar o celular durante um disparo não interrompe nada.

## 1. Testar no computador (antes de gerar o APK)

```bash
pip install "flet[all]==1.1.4" telethon==1.46.0
flet run src/main.py
```

Abre o app numa janela. Para ver a disposição de celular, redimensione a janela (estreita = retrato,
larga = paisagem). No computador os dados ficam na pasta `src/data/` — **não envie essa pasta a ninguém**.

## 2. Gerar o APK

```bash
pip install flet-cli==1.1.4 flet==1.1.4
flet build apk
```

O `flet build` baixa e instala sozinho o Java, o Flutter e o Android SDK. **A primeira vez demora
bastante e baixa alguns GB**; as seguintes são bem mais rápidas.
O arquivo sai em `build/apk/` (use o `app-release.apk`, ou o `app-arm64-v8a-release.apk`,
que é o que a maioria dos celulares atuais usa).

Se der erro, rode `flet doctor` e me mande a mensagem completa.

### Alternativa: gerar o APK na nuvem (sem instalar nada no computador)

1. Crie um repositório **privado** no GitHub e envie todo o conteúdo desta pasta
   (inclusive a pasta oculta `.github`). O `.gitignore` já impede o envio de sessão e dados.
2. No repositório, abra a aba **Actions** > **Gerar APK** > **Run workflow**.
3. Espere terminar (uns 15 a 30 minutos na primeira vez).
4. Abra a execução concluída e baixe o arquivo em **Artifacts** (vem dentro de um .zip).

Se o build falhar, abra a execução, copie o texto do passo que ficou vermelho e envie para quem mantém o app.

## 3. Instalar no celular

1. Passe o `.apk` para o celular (cabo, Drive, e-mail…).
2. Abra o arquivo. O Android vai pedir para permitir "instalar apps desconhecidos" dessa origem — permita.
3. Abra o app e faça login com seu API ID, API Hash e telefone (o código chega no Telegram).

O login do celular é uma sessão separada da do computador; os dois podem ficar logados ao mesmo tempo.

## Detalhes importantes

- **Fuso horário:** o Android nem sempre informa o fuso ao Python, então os agendamentos usam UTC-3
  (Brasília). Dá para mudar em ⋮ → *Fuso horário…*.
- **Disparo imediato:** o app precisa ficar aberto até terminar (o agendado o Telegram envia sozinho,
  mas só depois que o app termina de agendar).
- **Imagens:** o primeiro envio sobe o arquivo; os seguintes reaproveitam a imagem que já está no
  Telegram (o upload é mais lento no celular). Se isso falhar, o app volta ao envio normal.
- **Sessão do Telegram:** fica na área privada do app. Quem tiver o APK **não** tem sua sessão; só
  quem tiver acesso ao celular desbloqueado. "Sair" no app apaga a sessão.

## Estrutura

```
src/main.py          ponto de entrada
src/config.py        pastas de dados e configurações
src/tema.py          cores (as mesmas do programa do computador)
src/utils/           group_manager.py (igual ao do computador) e preferencias.py
src/nucleo/          regras sem tela: Telegram, disparo, filtros, datas (testadas)
src/ui/              telas: login e principal (retrato/paisagem)
tests/               testes (python tests/test_nucleo.py)
assets/              ícone, logo e fontes
```

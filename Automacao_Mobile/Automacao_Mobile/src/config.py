"""
Configurações do app de celular.

Os dados (sessão do Telegram, login, preferências, modelos) ficam na pasta privada do app.
No Android o Flet informa essa pasta em FLET_APP_STORAGE_DATA; no computador (testes) usa ./data.
"""
import os

PASTA_DATA = os.getenv("FLET_APP_STORAGE_DATA") or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "data"
)
LOGIN_FILE = os.path.join(PASTA_DATA, "login.json")
SESSION_FILE = os.path.join(PASTA_DATA, "session")

# Telegram
RATE_LIMIT_DELAY = 1  # segundos entre mensagens (igual ao programa do computador)

# Fuso horário usado nos agendamentos e nas datas exibidas (horas em relação ao UTC).
# O Android nem sempre informa o fuso ao Python, então ele é fixo e pode ser mudado no app.
FUSO_PADRAO_HORAS = -3  # Brasília

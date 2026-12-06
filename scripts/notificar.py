"""(Opcional) Envía el resumen del día a tu Telegram.

Solo funciona si en GitHub creaste los secretos TELEGRAM_TOKEN y TELEGRAM_CHAT_ID
(ver README, Parte 7). Si no existen, no hace nada.
"""
import os

import requests

from comun import SALIDA

LIMITE = 3900  # Telegram acepta 4096 caracteres por mensaje


def trozos(texto):
    bloque = ""
    for linea in texto.splitlines(keepends=True):
        if len(bloque) + len(linea) > LIMITE:
            yield bloque
            bloque = ""
        bloque += linea[:LIMITE]
    if bloque.strip():
        yield bloque


def main():
    token, chat = os.environ.get("TELEGRAM_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat:
        print("Telegram no configurado; no envío nada.")
        return
    ruta = SALIDA / "ultimo_resumen.txt"
    if not ruta.exists():
        return
    texto = ruta.read_text()
    # Al celular solo van los candidatos y el contexto; el rendimiento completo queda en GitHub
    corte = texto.find("RENDIMIENTO DEL MODELO")
    corto = texto[:corte] if corte > 0 else texto
    repo = os.environ.get("GITHUB_REPOSITORY")
    if repo:
        corto += (f"\nResumen completo para Claude:\n"
                  f"https://raw.githubusercontent.com/{repo}/main/salida/ultimo_resumen.txt\n")
    for parte in trozos(corto):
        r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                          data={"chat_id": chat, "text": parte, "disable_web_page_preview": "true"}, timeout=30)
        if not r.ok:
            print(f"[aviso] Telegram respondió {r.status_code}: {r.text[:200]}")
            return
    print("Resumen enviado a Telegram.")


if __name__ == "__main__":
    main()

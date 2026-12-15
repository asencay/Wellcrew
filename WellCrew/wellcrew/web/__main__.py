"""python -m wellcrew.web : yeni web arayüzünü başlatır.

Adres ve kapı ortam değişkenleriyle değişir: WELLCREW_WEB_HOST (varsayılan 127.0.0.1, yalnız bu bilgisayar) ve
WELLCREW_WEB_PORT (varsayılan 8600). Streamlit arayüzü 8501'de ayrıca çalışmaya devam edebilir."""
import os

import uvicorn


def main():
    host = os.getenv("WELLCREW_WEB_HOST", "127.0.0.1")
    port = int(os.getenv("WELLCREW_WEB_PORT", "8600"))
    uvicorn.run("wellcrew.web.server:app", host=host, port=port, log_level="info", access_log=False)


if __name__ == "__main__":
    main()

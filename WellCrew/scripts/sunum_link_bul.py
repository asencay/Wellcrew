"""sunum_link.bat'in yardımcısı: WellCrew'un açılmasını bekler, cloudflared'in verdiği geçici linki bulur,
kaydeder, panoya kopyalar ve dener.

Sadece sunum_link.bat çağırır. Linki sunum_link.txt'ye, durumu tools/link_durum.txt'ye yazar
(hazir / erisilemedi / alinamadi / uygulama_acilmadi). Link internetten açılıyorsa tarayıcıda da açar.
"""
import re
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"
LOGS = [TOOLS / "link_log.txt", TOOLS / "link_konsol.txt"]
LINK_FILE = ROOT / "sunum_link.txt"
STATUS_FILE = TOOLS / "link_durum.txt"
LOCAL_HEALTH = "http://127.0.0.1:8501/_stcore/health"
PATTERN = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")
API = "https://api.trycloudflare.com"  # cloudflared'in link istediği adres; sunum linki değil


def local_ready(url=LOCAL_HEALTH, seconds=240):
    """WellCrew bu bilgisayarda açıldı mı? (Proxy ayarı olsa bile doğrudan bağlanır.)"""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    end = time.time() + seconds
    while time.time() < end:
        try:
            with opener.open(url, timeout=3) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            pass
        time.sleep(1)
    return False


def port_report():
    """Sorun olursa 8501 portunu kimin dinlediğini tools/port_8501.txt'ye yazar."""
    try:
        out = subprocess.run(["netstat", "-ano"], capture_output=True, text=True, errors="ignore").stdout
        lines = [line for line in out.splitlines() if ":8501" in line]
        (TOOLS / "port_8501.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    except OSError:
        pass


def find_link(texts):
    for text in texts:
        for url in PATTERN.findall(text):
            if url != API:
                return url
    return None


def read_logs():
    texts = []
    for path in LOGS:
        try:
            texts.append(path.read_text(encoding="utf-8", errors="ignore"))
        except OSError:
            pass
    return texts


def wait_for_link(seconds=90):
    end = time.time() + seconds
    while time.time() < end:
        url = find_link(read_logs())
        if url:
            return url
        time.sleep(1)
    return None


def reachable(url, seconds=90):
    """Linkin internetten açılıp açılmadığını dener (Cloudflare üzerinden bu bilgisayara geri gelir)."""
    end = time.time() + seconds
    while time.time() < end:
        try:
            with urllib.request.urlopen(url + "/_stcore/health", timeout=5) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            pass
        time.sleep(2)
    return False


def copy_to_clipboard(text):
    try:
        return subprocess.run(["clip"], input=text, text=True).returncode == 0
    except OSError:
        return False


def main():
    print("WellCrew'un açılması bekleniyor (1-2 dakika sürebilir)...", flush=True)
    if not local_ready():
        STATUS_FILE.write_text("uygulama_acilmadi\n", encoding="ascii")
        port_report()
        print("\nWellCrew açılamadı. WellCrew penceresindeki yazıya bak.", flush=True)
        return 1
    print("WellCrew açıldı, link alınıyor...", flush=True)
    url = wait_for_link()
    if not url:
        STATUS_FILE.write_text("alinamadi\n", encoding="ascii")
        print("\nLink alınamadı. Bu pencereyi ve WellCrew penceresini kapatıp sunum_link.bat'a yeniden çift tıkla.",
              flush=True)
        return 1
    LINK_FILE.write_text(url + "\n", encoding="ascii")
    copied = copy_to_clipboard(url)
    ok = reachable(url)
    STATUS_FILE.write_text(("hazir " if ok else "erisilemedi ") + url + "\n", encoding="ascii")
    print("\n" + "=" * 64)
    print("  LINK: " + url)
    print("=" * 64)
    if ok:
        print("Link çalışıyor." + (" Panoya da kopyalandı: Ctrl+V ile yapıştırabilirsin." if copied else ""))
        webbrowser.open(url)
    else:
        print("Link henüz açılmıyor. Bir dakika sonra telefondan dene.")
    print("Sunum bitene kadar bu pencereyi ve WellCrew penceresini KAPATMA.")
    print("Siyah pencerelerin içine tıklama: tıklarsan program durabilir, Esc'ye basınca devam eder.", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())

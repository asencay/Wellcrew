"""Komut satırı: python -m wellcrew <komut>

Komutlar:
  status                 Ollama, model ve MCP durumunu gösterir
  demo [senaryo]         Demo verisi yükler (normal, dusuk_gun, uc_dusuk_gun, kacirilan)
  morning [--force]      Sabah kontrolünü çalıştırır
  weekly                 Gelecek haftayı planlar
  chat "mesaj"           Baş Koç'a bir mesaj gönderir
  kb                     Bilgi tabanını (RAG) yeniden oluşturur
  import-health DOSYA    Apple Health export.zip ya da export.xml içe aktarır
  model [ad]             Uygulamanın dil modelini gösterir ya da değiştirir (Ayarlar > Sistem > Dil modeli ile aynı)
"""
import sys


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__)
        return
    from . import db
    db.init_db()
    cmd, args = argv[0], argv[1:]
    if cmd == "status":
        from .llm import get_llm
        from .toolbox import get_toolbox
        print("Dil modeli:", get_llm().status())
        tb = get_toolbox()
        print("Araç kutusu:", tb.kind, tb.list_tools())
    elif cmd == "demo":
        from .services import demo_data
        print("Demo günü:", demo_data.load(args[0] if args else "dusuk_gun"))
    elif cmd == "morning":
        from .agents import head_coach
        r = head_coach.morning(force="--force" in args)
        print("\n".join(r.get("trace", [])))
        print(r["notification"])
    elif cmd == "weekly":
        from .agents import head_coach
        r = head_coach.weekly()
        print("\n".join(r["trace"]))
        print(r["summary"])
    elif cmd == "chat":
        from .agents import head_coach
        r = head_coach.chat(" ".join(args))
        print(r["reply"])
        print("--", " | ".join(r["trace"]))
    elif cmd == "kb":
        from .rag import KnowledgeBase
        kb = KnowledgeBase().build(force=True)
        print(f"Bilgi tabanı hazır: {len(kb.chunks)} parça ({kb.mode}).")
    elif cmd == "import-health":
        from .integrations import apple_health
        try:
            print(apple_health.import_file(args[0], progress=lambda n: print(f"{n} kayıt okundu...")))
        except apple_health.ExportError as e:
            print(e)
    elif cmd == "model":
        from . import config
        if args:
            db.set_setting("model", args[0])
        print("Dil modeli:", db.get_setting("model") or config.MODEL)
    else:
        print(f"Bilinmeyen komut: {cmd}\n{__doc__}")


if __name__ == "__main__":
    main()

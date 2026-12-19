"""Model karşılaştırma betiği: gerçek model yerine bir taklitle uçtan uca çalışıyor mu, rapor yazılıyor mu."""
from wellcrew.evaluation import model_compare
from wellcrew.llm import FakeLLM


class StubLLM(FakeLLM):
    """Gerçek model gibi davranan taklit: metin yazar; yapılandırılmış cevapları kural tabanlı üretir."""
    is_fake = False
    model = "taklit"

    def chat(self, messages, profile="aciklama", temperature=None, num_predict=None):
        return "Haftada en az 150 dakika orta tempolu kardiyo önerilir [1]."

    def status(self):
        return {"ollama": True, "model": True, "embed": True}


def test_compare_runs_every_part_and_writes_a_report():
    result = model_compare.run_model("taklit", StubLLM())
    assert len(result["routing"]) == len(model_compare.ROUTING)
    assert len(result["questions"]) == len(model_compare.QUESTIONS)
    assert result["safety"]["tp"] + result["safety"]["fn"] > 0 and result["morning"]["text"]
    text = model_compare.report([result, {"model": "yok:1b", "error": "model indirilmemiş"}])
    assert "## Özet" in text and "| taklit |" in text and "Mesaj türünü doğru bulma" in text
    assert "**yok:1b**: model indirilmemiş" in text


def test_model_command_changes_the_apps_model(capsys):
    from wellcrew import db
    from wellcrew.__main__ import main
    main(["model", "gemma3:12b"])
    main(["model"])
    assert capsys.readouterr().out.strip().splitlines()[-1] == "Dil modeli: gemma3:12b"
    assert db.get_setting("model") == "gemma3:12b"

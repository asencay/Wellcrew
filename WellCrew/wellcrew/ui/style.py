"""Arayüzün görünümü (CSS). Renk düzeni tokens.py'da (yumuşak açık zemin; tek koyu kart koçun kartı).

Sayfalar pencerenin tamamını kullanır (en fazla genişlik sınırı yok). Bugün sayfasında sohbet sağda durur ve sayfa
kaysa da görünür kalır; Takvim'de hafta saatli bir ızgaradır.

Bütün renk, boşluk, köşe, yazı, gölge ve hareket değerleri tokens.py'dan gelir (CSS'te --wc-* değişkenleri).
Renk kuralları: sayılar ve yazılar yazı renginde; her ölçüm kendi renginde (kutusunun ikonu ve grafiği); seçili
öğe (sayfa, gün, hafta, ölçüm) koç kartının koyu renginde; "accent" koçun takvimdeki antrenmanlarında, kayıtlardaki
antrenman günlerinde ve Streamlit'in kendi parçalarında (odak çizgisi, sekme çizgisi); düşük, orta ve iyi renkleri
yalnız durum için ve hep bir yazı ya da ikonla birlikte. Animasyonlar sayfa her
açıldığında bir kez oynar (.wc-anim); bilgisayarda "hareketi azalt" açıksa hiçbiri oynamaz.
"""
import streamlit as st

from .tokens import C, COACH_STATUS, css_vars

# Eski adlarla erişen kod için (grafikler).
TOKENS = {
    "bg": C["bg"], "surface": C["surface"], "text": C["ink"], "text2": C["ink2"], "muted": C["ink2"],
    "grid": C["line"], "border": C["line"], "good": C["good"], "warn": C["mid"], "bad": C["low"],
    "good_text": C["good"], "bad_text": C["low"], "accent": C["data"],
}

CSS = """
<style>
:root { __VARS__ --wc-coach-status-low: __CLOW__; --wc-coach-status-mid: __CMID__; --wc-coach-status-good: __CGOOD__; }

/* ---------- sayfa: pencerenin tamamı ---------- */
.stApp { background: var(--wc-bg); color: var(--wc-ink); font-family: var(--wc-font-text); }
.stApp p, .stApp li, .stApp label, .stApp button, .stApp input, .stApp textarea { font-family: var(--wc-font-text); }
[data-testid="stHeader"] { background: color-mix(in oklab, var(--wc-bg) 88%, transparent); backdrop-filter: blur(12px); }
.block-container, [data-testid="stMainBlockContainer"] { max-width: none; padding: 4.3rem 1.75rem 1.25rem; }
h1, h2, h3 { letter-spacing: -0.01em; color: var(--wc-ink); }
.wc-block { margin: 0; }
/* Streamlit her markdown'ın altına -1rem pay verir (son paragrafın boşluğunu yutmak için). Bizim HTML bloklarımızda
   paragraf boşluğu yok; kartın son bloğunda ve hemen ardından kart gelen blokta bu pay kartın alt boşluğunu yiyordu. */
[data-testid="stElementContainer"]:last-child [data-testid="stMarkdownContainer"]:has(> .wc-block),
[data-testid="stElementContainer"]:has(+ [data-testid="stLayoutWrapper"] > div[class*="st-key-card_"]) [data-testid="stMarkdownContainer"]:has(> .wc-block) { margin-bottom: 0; }
.wc-ic { width: 1.05em; height: 1.05em; flex: none; vertical-align: -0.15em; }

/* üst menü (Bugün, Takvim, Kayıtlar, Ayarlar): hap biçimli sekmeler */
[data-testid="stTopNavLinkContainer"] a, [data-testid="stTopNavLink"] { border-radius: var(--wc-radius-pill) !important; }
[data-testid="stTopNavLink"] span { color: var(--wc-ink2); font-weight: 600; }
[data-testid="stTopNavLink"][aria-current="page"], [data-testid="stTopNavLink"].active,
[data-testid="stTopNavLink"][data-active="true"] { background: var(--wc-coach) !important; }
[data-testid="stTopNavLink"][aria-current="page"] span, [data-testid="stTopNavLink"][data-active="true"] span { color: var(--wc-coach-ink); }
[data-testid="stTopNavLink"] [data-testid="stIconMaterial"] { font-size: 1.15rem; }

/* Streamlit düğmeleri: ikincil düğme kart renginde, ana düğme koç renginde, üçüncül düğme yazı gibi */
.stApp button[kind="secondary"], .stApp [data-testid="stPopover"] button[kind="secondary"] {
  background: var(--wc-surface); border: 1px solid var(--wc-line); color: var(--wc-ink); font-weight: 600;
  border-radius: var(--wc-radius-pill); transition: border-color var(--wc-fast) ease, background var(--wc-fast) ease; }
.stApp button[kind="secondary"]:hover, .stApp [data-testid="stPopover"] button[kind="secondary"]:hover { border-color: var(--wc-ink2); color: var(--wc-ink); }
.stApp button[kind="primary"], .stApp button[kind="primaryFormSubmit"] { background: var(--wc-coach); border-color: var(--wc-coach);
  color: var(--wc-coach-ink); border-radius: var(--wc-radius-pill); font-weight: 650; }
.stApp button[kind="primary"]:hover, .stApp button[kind="primaryFormSubmit"]:hover { background: var(--wc-coach-hi); border-color: var(--wc-coach-hi); color: var(--wc-coach-ink); }
.stApp button[kind="tertiary"] { color: var(--wc-ink2); font-weight: 600; }
.stApp button[kind="tertiary"]:hover { color: var(--wc-ink); }
div[data-testid="stPopoverBody"], div[data-baseweb="popover"] > div { background: var(--wc-surface); }
[data-testid="stDialog"] [role="dialog"] { background: var(--wc-surface); border-radius: var(--wc-radius-xl); }
/* seçim düğmeleri (gün, hafta, ölçüm, süre): seçili olan koç renginde */
[data-testid="stButtonGroup"] button { border-radius: var(--wc-radius-pill) !important; font-weight: 600; }
/* (Streamlit 1.66'da seçili düğmede kind yok, aria-checked="true" var; eski sürümler için kind de duruyor.
   Streamlit kendi seçili rengini daha güçlü bir kuralla verdiği için burada !important gerekiyor.) */
[data-testid="stButtonGroup"] button[aria-checked="true"], [data-testid="stButtonGroup"] button[kind="segmented_controlActive"],
[data-testid="stButtonGroup"] button[kind="pillsActive"] { background: var(--wc-coach) !important; border-color: var(--wc-coach) !important;
  color: var(--wc-coach-ink) !important; }
[data-testid="stButtonGroup"] button[aria-checked="true"] *, [data-testid="stButtonGroup"] button[kind="segmented_controlActive"] *,
[data-testid="stButtonGroup"] button[kind="pillsActive"] * { color: var(--wc-coach-ink) !important; }

/* ---------- sayfa başlığı (tek satır) ---------- */
.wc-head { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 16px; margin: 0 0 4px; }
.wc-h1 { font-family: var(--wc-font-display); font-variation-settings: "wdth" 88, "opsz" 36; font-size: 30px;
  font-weight: var(--wc-weight-bold); line-height: 1.1; letter-spacing: -.015em; color: var(--wc-ink); }
.wc-date { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 10px; color: var(--wc-ink2); font-size: var(--wc-text-sm); }
.wc-tagdemo { background: color-mix(in oklab, var(--wc-mid) 22%, var(--wc-surface)); color: var(--wc-ink); font-weight: 700;
  letter-spacing: .02em; font-size: var(--wc-text-xs); padding: 2px 9px; border-radius: var(--wc-radius-pill); }
.wc-sync { display: inline-flex; gap: 6px; align-items: center; }
div[class*="st-key-card_banner"] { padding: 10px 16px; border-radius: var(--wc-radius-lg); }
.wc-banner { display: flex; gap: 12px; align-items: center; color: var(--wc-ink2); font-size: .9rem; line-height: 1.45; }
.wc-banner b { color: var(--wc-ink); }
.wc-banner > .wc-ic { width: 18px; height: 18px; color: var(--wc-ink); }

/* ---------- kartlar: anahtarı card_ ile başlayan Streamlit kutuları ---------- */
div[class*="st-key-card_"] {
  background: var(--wc-surface); border-radius: var(--wc-radius-xl); padding: 18px 20px 16px;
  box-shadow: var(--wc-shadow-card); animation: wc-rise var(--wc-enter) var(--wc-ease) both; }
.wc-card-title { display: flex; align-items: baseline; gap: 8px; font-size: var(--wc-text-lg); font-weight: 650;
  color: var(--wc-ink); line-height: 1.2; }
.wc-card-title .wc-ic { color: var(--wc-ink2); align-self: center; }
.wc-card-title small { font-size: var(--wc-text-sm); font-weight: 500; color: var(--wc-ink2); }
.wc-card-title .wc-right { margin-left: auto; font-size: var(--wc-text-sm); font-weight: 500; color: var(--wc-ink2); }
.wc-card-title .wc-right b { font-size: var(--wc-text-lg); color: var(--wc-ink); font-weight: 650; }
.wc-muted { color: var(--wc-ink2); font-size: .84rem; }
.wc-section { font-size: var(--wc-text-lg); font-weight: 650; color: var(--wc-ink); margin: 22px 0 10px; }
.wc-empty { color: var(--wc-ink2); font-size: .9rem; line-height: 1.45; }
.wc-mnote { color: var(--wc-ink2); font-size: var(--wc-text-xs); margin-top: 8px; }
.wc-tag { margin-left: auto; font-size: .72rem; font-weight: 700; padding: 3px 9px; border-radius: 999px; background: var(--wc-inset); color: var(--wc-ink2); white-space: nowrap; }
.wc-pill { margin-left: auto; flex: none; font-size: 12.5px; font-weight: 650; padding: 3px 10px; border-radius: 999px;
  background: var(--wc-inset); color: var(--wc-ink); font-variant-numeric: tabular-nums; white-space: nowrap; }

/* ---------- Bugün: koçun kartı (sayfadaki tek koyu kart) ---------- */
div.st-key-card_coach { background: radial-gradient(70% 120% at 100% 0%, var(--wc-glow-soft), transparent 70%),
  linear-gradient(150deg, var(--wc-coach-hi), var(--wc-coach) 62%); color: var(--wc-coach-ink);
  box-shadow: var(--wc-shadow-raised); padding: 20px 24px 16px; }
.wc-hring { display: flex; flex-direction: column; align-items: center; }
.wc-ringwrap { position: relative; width: 150px; max-width: 100%; }
.wc-ring { display: block; width: 100%; height: auto; overflow: visible; }
.wc-center { position: absolute; inset: 0; display: flex; flex-direction: column; align-items: center; justify-content: center; }
.wc-score { font-family: var(--wc-font-display); font-size: 58px; line-height: .85; font-weight: 700; letter-spacing: -.03em;
  font-variation-settings: "wdth" 78, "opsz" 96; color: var(--wc-coach-ink); font-variant-numeric: tabular-nums; }
.wc-score.wc-none { color: var(--wc-coach-ink2); }
.wc-of { color: var(--wc-coach-ink2); font-size: 12.5px; margin-top: 4px; }
.wc-hstate { display: flex; align-items: center; gap: 7px; margin-top: 8px; font-size: var(--wc-text-sm); color: var(--wc-coach-ink2); }
.wc-hstate b { color: var(--wc-coach-ink); font-size: 15px; }
.wc-hstate i { width: 9px; height: 9px; border-radius: 50%; }
.wc-hstate i.low { background: var(--wc-coach-status-low); } .wc-hstate i.mid { background: var(--wc-coach-status-mid); }
.wc-hstate i.good { background: var(--wc-coach-status-good); }
.wc-eyebrow { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; color: var(--wc-coach-ink2);
  font-size: var(--wc-text-sm); font-weight: 600; }
.wc-decision { font-family: var(--wc-font-display); font-variation-settings: "wdth" 90, "opsz" 36; font-size: 27px;
  line-height: 1.17; font-weight: 620; letter-spacing: -.01em; color: var(--wc-coach-ink); margin: 10px 0 8px; max-width: 34ch; text-wrap: balance; }
.wc-also { display: flex; gap: 8px; align-items: flex-start; color: color-mix(in oklab, var(--wc-coach-ink) 86%, var(--wc-coach)); font-size: 15px; margin: 0 0 4px; }
.wc-also .wc-ic { color: var(--wc-coach-ink2); margin-top: 3px; }
.wc-why { color: color-mix(in oklab, var(--wc-coach-ink) 78%, var(--wc-coach)); margin: 2px 0 6px; max-width: 62ch; font-size: .95rem; line-height: 1.5; }
.wc-hnote { color: var(--wc-coach-ink2); font-size: 13px; margin: 6px 0 2px; max-width: 260px; }
.wc-hnote .wc-track { margin-top: 6px; background: var(--wc-coach-track); }
.wc-hnote .wc-fill { background: var(--wc-coach-ink); }
.wc-coach-done { display: flex; gap: 10px; align-items: center; font-size: var(--wc-text-md); color: var(--wc-coach-ink); margin: 6px 0 2px; }
.wc-coach-done .wc-ic { width: 20px; height: 20px; }
div.st-key-card_coach button[kind="secondary"], div.st-key-card_coach [data-testid="stPopover"] button[kind="secondary"] {
  background: transparent; color: var(--wc-coach-ink); border: 1px solid color-mix(in oklab, var(--wc-coach-ink) 30%, transparent); }
div.st-key-card_coach button[kind="secondary"]:hover, div.st-key-card_coach [data-testid="stPopover"] button[kind="secondary"]:hover {
  border-color: color-mix(in oklab, var(--wc-coach-ink) 65%, transparent); color: var(--wc-coach-ink); }
div.st-key-card_coach button[kind="primary"] { background: var(--wc-coach-ink); color: var(--wc-coach); border-color: var(--wc-coach-ink); }
div.st-key-card_coach button[kind="primary"]:hover { background: color-mix(in oklab, var(--wc-coach-ink) 88%, var(--wc-coach)); color: var(--wc-coach); }
div.st-key-card_coach button[kind="primary"] *, div.st-key-card_coach button[kind="primary"]:hover * { color: var(--wc-coach); }
div.st-key-card_coach button[kind="tertiary"], div.st-key-card_coach button[kind="tertiary"] * { color: var(--wc-coach-ink2); }
div.st-key-card_coach button[kind="tertiary"]:hover, div.st-key-card_coach button[kind="tertiary"]:hover * { color: var(--wc-coach-ink); }
div.st-key-card_coach [data-testid="stMarkdownContainer"] p { color: inherit; }
div.st-key-coach_buttons { margin-top: 4px; }

/* ---------- Bugün: dört ölçüm kutusu ---------- */
.wc-tiles { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 14px; }
.wc-t { background: var(--wc-surface); border-radius: var(--wc-radius-lg); padding: 14px 16px 12px; box-shadow: var(--wc-shadow-card);
  display: flex; flex-direction: column; gap: 4px; min-width: 0; }
.wc-tn { display: flex; gap: 8px; align-items: center; color: var(--wc-ink2); font-size: var(--wc-text-sm); font-weight: 600; }
.wc-tchip { width: 26px; height: 26px; border-radius: 8px; display: grid; place-items: center; flex: none;
  background: color-mix(in oklab, var(--c) 15%, var(--wc-surface)); color: var(--c); }
.wc-tchip .wc-ic { width: 15px; height: 15px; vertical-align: 0; }
.wc-tn span:last-child { margin-left: auto; font-weight: 500; font-size: var(--wc-text-xs); white-space: nowrap; }
.wc-tn span:nth-child(2) { min-width: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.wc-tv { font-family: var(--wc-font-display); font-variation-settings: "wdth" 88, "opsz" 36; font-size: var(--wc-text-xl); font-weight: 650;
  line-height: 1.05; letter-spacing: -.01em; white-space: nowrap; color: var(--wc-ink); font-variant-numeric: tabular-nums; }
.wc-tv small { font-family: var(--wc-font-text); font-size: 13px; font-weight: 500; color: var(--wc-ink2); margin: 0 3px; letter-spacing: 0; }
.wc-tv.wc-none { color: var(--wc-ink2); }
.wc-tnote { display: flex; gap: 5px; align-items: flex-start; font-size: var(--wc-text-xs); color: var(--wc-ink2); min-height: 19px; line-height: 1.3; }
.wc-tnote .wc-ic { margin-top: 1px; }
.wc-ic.low { color: var(--wc-low); } .wc-ic.good { color: var(--wc-good); } .wc-ic.mid { color: var(--wc-mid); }
.wc-t .wc-spark2 { margin-top: auto; padding-top: 4px; display: block; width: 100%; height: auto; overflow: visible; }
.wc-t .wc-stagebar { display: flex; gap: 2px; height: 8px; border-radius: 999px; overflow: hidden; margin-top: auto; }
.wc-stagebar i { display: block; height: 100%; min-width: 3px; }
.wc-stagelegend { display: flex; flex-wrap: wrap; gap: 2px 10px; margin-top: 6px; font-size: var(--wc-text-xs); color: var(--wc-ink2); }
.wc-stagelegend span { display: inline-flex; gap: 5px; align-items: center; white-space: nowrap; }
.wc-stagelegend i { width: 8px; height: 8px; border-radius: 50%; }
.wc-t .wc-tbar { margin-top: auto; }
.wc-t-empty { color: var(--wc-ink2); font-size: .82rem; line-height: 1.4; margin-top: 4px; }
.wc-track { height: 8px; border-radius: 999px; overflow: hidden; background: var(--wc-track); }
.wc-track.thin { height: 6px; }
.wc-fill { height: 100%; border-radius: 999px; transform-origin: left center; background: var(--wc-accent); }

/* ---------- grafikler ---------- */
.wc-chartbox { container-type: inline-size; margin-top: 6px; }
.wc-chartbox .wc-cn { display: none; }
@container (max-width: 520px) { .wc-chartbox .wc-cw { display: none; } .wc-chartbox .wc-cn { display: block; } }
.wc-chartbox .wc-cx, .wc-chartbox .wc-cxx { display: none; }
@container (min-width: 1100px) { .wc-chartbox.has-x .wc-cw { display: none; } .wc-chartbox.has-x .wc-cx { display: block; } }
@container (min-width: 1600px) { .wc-chartbox.has-xx .wc-cw, .wc-chartbox.has-xx .wc-cx { display: none; }
  .wc-chartbox.has-xx .wc-cxx { display: block; } }
.wc-chart { display: block; width: 100%; height: auto; overflow: visible; }
.wc-svg-muted { fill: var(--wc-ink2); font-size: 12px; }
div.st-key-card_trend [data-testid="stButtonGroup"] button { min-height: 32px; padding: 2px 12px; }

/* ---------- Bugün: sohbet (sağda, sayfa kaysa da görünür) ---------- */
[data-testid="stColumn"]:has(div.st-key-card_chat) { position: sticky; top: 4.3rem; align-self: flex-start; }
div.st-key-card_chat { padding: 14px 16px 14px; gap: 10px; }
.wc-chathead { display: flex; align-items: center; gap: 12px; padding-bottom: 12px; border-bottom: 1px solid var(--wc-line); }
.wc-avatar { width: 40px; height: 40px; border-radius: 50%; background: var(--wc-coach); color: var(--wc-coach-ink);
  display: grid; place-items: center; flex: none; }
.wc-avatar .wc-ic { width: 20px; height: 20px; }
.wc-chathead-text { min-width: 0; }
.wc-chathead-text b { display: block; font-size: 17px; color: var(--wc-ink); line-height: 1.2; }
.wc-chathead-text span { display: block; font-size: 13px; color: var(--wc-ink2); }
.wc-model { margin-left: auto; font-size: 12px; font-weight: 600; padding: 3px 10px; border-radius: 999px; background: var(--wc-inset);
  color: var(--wc-ink2); white-space: nowrap; cursor: help; }
/* Sohbetin yüksekliği pencereye göre (st.container(height=520) yalnız başlangıç değeri; yükseklik dıştaki
   sarmalayıcıda tutulduğu için onu değiştiriyoruz). */
[data-testid="stLayoutWrapper"]:has(> div.st-key-wc_chat_log) { --wc-log: max(260px, calc(100vh - 20rem));
  flex: 0 0 var(--wc-log) !important; height: var(--wc-log) !important; }
div.st-key-wc_chat_log { padding-right: 4px; }
div.st-key-card_chat [data-testid="stChatMessage"] { background: transparent !important; padding: 2px 0; gap: 10px; align-items: flex-end; }
div.st-key-card_chat [data-testid="stChatMessageContent"] { background: var(--wc-inset); border-radius: 18px 18px 18px 6px;
  padding: 10px 14px; flex: 0 1 auto; max-width: 86%; min-width: 0; }
div.st-key-card_chat [data-testid="stChatMessageContent"] p { font-size: 15px; line-height: 1.5; }
div.st-key-card_chat [data-testid="stChatMessageContent"] [data-testid="stMarkdownContainer"] { margin-bottom: 0; }
div.st-key-card_chat [data-testid="stChatMessageContent"] [data-testid="stMarkdownContainer"] > :last-child { margin-bottom: 0; }
div.st-key-card_chat [data-testid="stChatMessage"]:has([aria-label="Chat message from user"]) { flex-direction: row-reverse; }
div.st-key-card_chat [aria-label="Chat message from user"] { background: var(--wc-coach); border-radius: 18px 18px 6px 18px; }
div.st-key-card_chat [aria-label="Chat message from user"] * { color: var(--wc-coach-ink) !important; }
div.st-key-card_chat [data-testid="stChatMessage"]:has([aria-label="Chat message from user"]) [data-testid="stChatMessageAvatarCustom"] { display: none; }
div.st-key-card_chat [data-testid="stChatMessageAvatarCustom"] { width: 30px; height: 30px; min-width: 30px; border-radius: 50%;
  background: var(--wc-coach); display: flex; align-items: center; justify-content: center; }
div.st-key-card_chat [data-testid="stChatMessageAvatarCustom"] span { color: var(--wc-coach-ink) !important; font-size: 17px !important; }
div.st-key-card_chat [data-testid="stChatInput"] > div { background: var(--wc-bg); border-radius: var(--wc-radius-lg); }
div.st-key-card_chat [data-testid="stButtonGroup"] button { min-height: 30px; padding: 2px 12px; font-size: 13.5px; }

/* ---------- Koçun yaptıkları (pencere) ---------- */
.wc-act b { display: block; color: var(--wc-ink); font-weight: 600; font-size: .92rem; line-height: 1.35; }
.wc-act span { color: var(--wc-ink2); font-size: .82rem; }
.wc-act.off b { color: var(--wc-ink2); text-decoration: line-through; }

/* ---------- Takvim: saatli hafta ---------- */
div.st-key-cal_tools, div.st-key-rec_tools { margin-bottom: 4px; }
div[class*="st-key-cal_day_"] button { padding: 2px 4px; min-width: 0; }
/* Bir saatin yüksekliği pencereye göre: takvim ekranı doldurur (alçak ekranda en az 40px, sayfa kayar). */
.wc-cal { --hh: clamp(40px, calc((100vh - 300px) / var(--hours)), 72px); background: var(--wc-surface); border-radius: var(--wc-radius-xl); box-shadow: var(--wc-shadow-card);
  padding: 14px 16px 12px 8px; animation: wc-rise var(--wc-enter) var(--wc-ease) both; }
.wc-cal-head, .wc-cal-body { display: grid; grid-template-columns: 50px repeat(7, minmax(0, 1fr)); column-gap: 6px; }
.wc-cal-head { margin-bottom: 8px; }
.wc-cal-dh { display: flex; flex-direction: column; align-items: center; padding: 6px 0 7px; border-radius: 14px; color: var(--wc-ink2);
  font-size: 13px; font-weight: 600; line-height: 1.2; }
.wc-cal-dh b { font-family: var(--wc-font-display); font-variation-settings: "wdth" 88, "opsz" 36; font-size: 22px; color: var(--wc-ink);
  font-weight: 650; font-variant-numeric: tabular-nums; }
.wc-cal-dh.past b { color: var(--wc-ink2); }
.wc-cal-dh.today { background: var(--wc-coach); color: var(--wc-coach-ink2); }
.wc-cal-dh.today b { color: var(--wc-coach-ink); }
.wc-cal-dh.sel:not(.today) { box-shadow: inset 0 0 0 2px var(--wc-coach); }
.wc-cal-body { position: relative; height: calc(var(--hours) * var(--hh)); margin-top: 6px; }
.wc-cal-hours { position: relative; }
.wc-cal-hours span { position: absolute; right: 8px; transform: translateY(-50%); font-size: 11.5px; color: var(--wc-ink2);
  font-variant-numeric: tabular-nums; }
.wc-cal-hours span:first-child { transform: none; }
.wc-cal-col { position: relative; border-radius: 10px; background-image: linear-gradient(to bottom, var(--wc-line) 1px, transparent 1px);
  background-size: 100% var(--hh); }
.wc-cal-col.today { background-color: color-mix(in oklab, var(--wc-accent) 6%, transparent); }
.wc-cal-col.sel:not(.today) { background-color: color-mix(in oklab, var(--wc-ink) 3%, transparent); }
.wc-cal-ev { position: absolute; z-index: 2; border-radius: 9px; padding: 3px 7px 3px 8px; overflow: hidden; font-size: 12.5px;
  line-height: 1.18; display: flex; flex-direction: column; gap: 1px; container-type: size; }
.wc-cal-ev b { display: flex; align-items: center; gap: 5px; font-weight: 650; min-width: 0; }
.wc-cal-ev b span { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.wc-cal-ev b .wc-ic { width: 13px; height: 13px; opacity: .85; flex: none; }
.wc-cal-ev small { font-size: 11.5px; opacity: .88; font-variant-numeric: tabular-nums; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.wc-cal-ev em { font-style: normal; font-weight: 700; }
.wc-cal-ev.short { justify-content: center; }
.wc-cal-ev.short small { display: none; }
/* İki satıra yer yoksa (kısa etkinlik, alçak ekran) saat satırı gizlenir; saat üstüne gelince görünür. */
@container (max-height: 29px) { .wc-cal-ev small { display: none; } }
.wc-cal-ev.user { background: var(--wc-inset); color: var(--wc-ink2); box-shadow: inset 0 0 0 1px var(--wc-line); }
.wc-cal-ev.user b { color: var(--wc-ink); font-weight: 600; }
.wc-cal-ev.training { background: var(--wc-accent); color: var(--wc-accent-ink); box-shadow: 0 2px 8px var(--wc-accent-shadow); }
.wc-cal-ev.cardio, .wc-cal-ev.light { background: color-mix(in oklab, var(--wc-accent) 15%, var(--wc-surface));
  color: var(--wc-ink); box-shadow: inset 3px 0 0 var(--wc-accent); }
.wc-cal-ev.mealprep { background: color-mix(in oklab, var(--wc-fuel) 15%, var(--wc-surface)); color: var(--wc-ink);
  box-shadow: inset 3px 0 0 var(--wc-fuel); }
.wc-cal-ev.hafif { outline: 1.5px dashed var(--wc-accent); outline-offset: -1.5px; }
.wc-cal-ev.iptal { opacity: .55; text-decoration: line-through; }
.wc-cal-ghost { position: absolute; z-index: 1; border-radius: 9px; border: 1.5px dashed color-mix(in oklab, var(--wc-ink2) 70%, transparent);
  background: repeating-linear-gradient(135deg, transparent 0 6px, color-mix(in oklab, var(--wc-ink2) 9%, transparent) 6px 7px);
  display: flex; align-items: flex-end; gap: 4px; padding: 3px 7px; color: var(--wc-ink2); }
.wc-cal-ghost span { font-size: 11px; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; text-decoration: line-through; }
.wc-cal-now { position: absolute; z-index: 3; left: -3px; right: 0; height: 2px; background: var(--wc-low); border-radius: 2px; }
.wc-cal-now::before { content: ""; position: absolute; left: -4px; top: -4px; width: 10px; height: 10px; border-radius: 50%; background: var(--wc-low); }
.wc-cal-legend { display: flex; flex-wrap: wrap; gap: 6px 18px; margin: 14px 0 0 56px; font-size: 12.5px; color: var(--wc-ink2); }
.wc-cal-legend span { display: inline-flex; align-items: center; gap: 7px; }
.wc-cal-legend i { width: 14px; height: 10px; border-radius: 3px; }
.wc-cal-legend i.training { background: var(--wc-accent); }
.wc-cal-legend i.cardio { background: color-mix(in oklab, var(--wc-accent) 15%, var(--wc-surface)); box-shadow: inset 2px 0 0 var(--wc-accent); }
.wc-cal-legend i.user { background: var(--wc-inset); box-shadow: inset 0 0 0 1px var(--wc-line); }
.wc-cal-legend i.ghost { border: 1.5px dashed var(--wc-ink2); }

/* Takvim: seçilen günün kartı */
div.st-key-card_day { gap: 8px; }
.wc-dayhead { display: flex; align-items: center; gap: 10px; }
.wc-dayhead b { font-family: var(--wc-font-display); font-variation-settings: "wdth" 90, "opsz" 36; font-size: 22px; font-weight: 650; color: var(--wc-ink); }
.wc-badge2 { font-size: 12px; font-weight: 700; padding: 2px 10px; border-radius: 999px; background: var(--wc-coach); color: var(--wc-coach-ink); }
.wc-sec { display: flex; align-items: baseline; gap: 8px; margin: 8px 0 2px; font-size: 13px; font-weight: 700; letter-spacing: .03em;
  text-transform: uppercase; color: var(--wc-ink2); }
.wc-sec span { margin-left: auto; text-transform: none; letter-spacing: 0; font-weight: 600; font-size: 12.5px; }
.wc-prog { display: grid; grid-template-columns: 46px minmax(0, 1fr) auto; gap: 10px; align-items: center; padding: 7px 0;
  border-top: 1px solid var(--wc-line); font-size: 14px; color: var(--wc-ink2); }
.wc-prog:first-of-type { border-top: 0; }
.wc-prog > span { font-variant-numeric: tabular-nums; }
.wc-prog b { display: flex; gap: 7px; align-items: center; color: var(--wc-ink); font-weight: 600; min-width: 0; }
.wc-prog b .wc-ic { color: var(--wc-ink2); }
.wc-prog.coach b .wc-ic { color: var(--wc-accent); }
.wc-prog em { font-style: normal; font-size: 11.5px; font-weight: 700; padding: 2px 8px; border-radius: 999px; background: var(--wc-inset); color: var(--wc-ink2); }
.wc-xrow { display: flex; align-items: center; gap: 10px; padding: 7px 0; border-top: 1px solid var(--wc-line); font-size: 14px; color: var(--wc-ink2); min-width: 0; }
.wc-sec + .wc-xrow, .wc-dcard-head + .wc-xrow { border-top: 0; }
.wc-xrow b { color: var(--wc-ink); font-weight: 600; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.wc-dose { flex: none; min-width: 40px; font-variant-numeric: tabular-nums; color: var(--wc-ink2); font-weight: 600; }
.wc-slot { flex: none; min-width: 62px; color: var(--wc-ink2); font-weight: 600; font-size: 13px; }
.wc-xi { width: 30px; height: 30px; border-radius: 10px; background: var(--wc-inset); color: var(--wc-ink2); display: grid; place-items: center; flex: none; }
.wc-xi .wc-ic { width: 15px; height: 15px; }
.wc-shop { columns: 2 200px; column-gap: 24px; }
.wc-shop div { break-inside: avoid; margin-bottom: 12px; }
.wc-shop b { display: block; font-size: 13px; color: var(--wc-ink); margin-bottom: 4px; }
.wc-shop span { display: block; font-size: 13.5px; color: var(--wc-ink2); padding: 2px 0; }
.wc-shop span::before { content: ""; display: inline-block; width: 10px; height: 10px; border: 1.5px solid var(--wc-ink2); border-radius: 3px;
  margin-right: 8px; vertical-align: -1px; }

/* ---------- Kayıtlar ---------- */
.wc-strip { display: grid; grid-template-columns: repeat(var(--n), minmax(0, 1fr)); gap: 6px; margin-top: 12px; }
.wc-sd { display: flex; flex-direction: column; align-items: center; gap: 2px; padding: 8px 0 10px; border-radius: 14px; background: var(--wc-inset); }
.wc-sd small { font-size: 11.5px; color: var(--wc-ink2); font-weight: 600; }
.wc-sd b { font-family: var(--wc-font-display); font-size: 18px; font-weight: 650; color: var(--wc-ink); font-variant-numeric: tabular-nums; }
.wc-sd i { width: 26px; height: 26px; border-radius: 50%; margin-top: 4px; background: var(--wc-track); font-style: normal;
  display: grid; place-items: center; font-size: 12px; font-weight: 700; color: var(--wc-coach-ink); }
.wc-sd.on i { background: var(--wc-accent); color: var(--wc-accent-ink); }
.wc-sd i .wc-ic { width: 14px; height: 14px; }
.wc-sd.today { box-shadow: inset 0 0 0 2px var(--wc-coach); }
.wc-daygrid { display: grid; grid-template-columns: repeat(auto-fit, minmax(290px, 1fr)); gap: 14px; margin: 16px 0 14px; }
.wc-dcard { background: var(--wc-surface); border-radius: var(--wc-radius-lg); padding: 14px 16px 10px; box-shadow: var(--wc-shadow-card);
  animation: wc-rise var(--wc-enter) var(--wc-ease) both; min-width: 0; }
.wc-dcard-head { display: flex; align-items: baseline; gap: 8px; margin-bottom: 4px; }
.wc-dcard-head b { font-size: 16px; color: var(--wc-ink); }
.wc-dcard-head span { color: var(--wc-ink2); font-size: 13px; }
.wc-dcard-head em { margin-left: auto; font-style: normal; font-size: 13px; font-weight: 650; color: var(--wc-ink); }
.wc-src { font-size: 11px; font-weight: 700; padding: 2px 8px; border-radius: 999px; white-space: nowrap; flex: none; }
.wc-src.chat { background: var(--wc-coach); color: var(--wc-coach-ink); }
.wc-mgrid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 14px; margin-bottom: 14px; }
.wc-mgrid .wc-t { padding: 16px 18px 12px; }
.wc-foot { display: flex; gap: 8px; align-items: center; margin-top: 18px; color: var(--wc-ink2); font-size: 13px; }

/* ---------- Ayarlar ---------- */
.wc-flow { display: grid; grid-template-columns: repeat(5, 1fr); gap: 10px; }
.wc-step { position: relative; padding: 14px; border-radius: var(--wc-radius-lg); background: var(--wc-surface); box-shadow: var(--wc-shadow-card); }
.wc-step:not(:last-child)::after { content: "→"; position: absolute; right: -14px; top: 38%; color: var(--wc-ink2); font-size: 1.1rem; }
.wc-icon { width: 32px; height: 32px; border-radius: 10px; display: grid; place-items: center; font-size: 17px; background: var(--wc-inset); color: var(--wc-ink2); }
.wc-step .wc-icon { margin-bottom: 8px; }
.wc-step b { display: block; color: var(--wc-ink); font-size: .92rem; margin-bottom: 4px; }
.wc-step p { margin: 0; color: var(--wc-ink2); font-size: .8rem; line-height: 1.4; }
.wc-inv { display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 12px; }
.wc-tile { position: relative; overflow: hidden; padding: 16px 16px 12px; border-radius: var(--wc-radius-lg); background: var(--wc-surface); box-shadow: var(--wc-shadow-card); }
.wc-tile-top { display: flex; align-items: center; gap: 9px; }
.wc-tile-name { color: var(--wc-ink2); font-weight: 600; font-size: .92rem; }
.wc-inv p { margin: 6px 0 0; font-size: .82rem; color: var(--wc-ink2); line-height: 1.45; }
.wc-inv p b { color: var(--wc-ink); font-weight: 600; }
.wc-badge { margin-left: auto; font-size: .74rem; font-weight: 700; padding: 3px 9px; border-radius: 999px; }
.wc-badge.ok { background: color-mix(in oklab, var(--wc-good) 16%, var(--wc-surface)); color: var(--wc-good); }
.wc-badge.no { background: color-mix(in oklab, var(--wc-mid) 20%, var(--wc-surface)); color: var(--wc-ink); }
.wc-teamnote { color: var(--wc-ink2); font-size: .9rem; line-height: 1.45; margin: 8px 0 10px; }
.wc-team { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 14px; }
.wc-agent { display: inline-flex; align-items: center; gap: 6px; padding: 4px 11px 4px 9px; border-radius: var(--wc-radius-pill);
  background: var(--wc-inset); color: var(--wc-ink2); font-size: var(--wc-text-sm); font-weight: 600; white-space: nowrap; }
.wc-agent .wc-ic { width: 14px; height: 14px; }
.wc-agent.on { background: var(--wc-coach); color: var(--wc-coach-ink); }
.wc-run { color: var(--wc-ink2); font-size: .9rem; margin: 0 0 8px; padding-top: 12px; border-top: 1px solid var(--wc-line); overflow-wrap: anywhere; }
.wc-run b { color: var(--wc-ink); }
.wc-steps { list-style: none; counter-reset: wcstep; margin: 0 0 8px; padding: 0; display: flex; flex-direction: column; gap: 9px; }
.wc-steps li { counter-increment: wcstep; display: grid; grid-template-columns: 22px 96px minmax(0, 1fr); gap: 10px;
  align-items: baseline; color: var(--wc-ink); font-size: .9rem; line-height: 1.45; }
.wc-steps li::before { content: counter(wcstep); width: 20px; height: 20px; border-radius: 50%; background: var(--wc-inset);
  color: var(--wc-ink2); font-size: 12px; font-weight: 700; display: grid; place-items: center; align-self: start; }
.wc-step-agent { font-weight: 650; color: var(--wc-ink); }

/* ---------- animasyonlar: sayfa her açıldığında bir kez (.wc-anim), hareketi azalt açıksa hiç ---------- */
/* Küçüktür işareti yerine CSS kaçışı (3C): Streamlit'in HTML temizleyicisi o işaret geçen stil bloğunu siler. */
@property --wc-n { syntax: '\\3C integer>'; inherits: false; initial-value: 0; }
.wc-count { --wc-n: var(--to); counter-reset: wcn var(--wc-n); }
.wc-count::after { content: counter(wcn); }
.wc-sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; }
.wc-arc, .wc-line { stroke-dasharray: 100 200; }
@media (prefers-reduced-motion: no-preference) {
  .wc-anim .wc-up { animation: wc-rise var(--wc-enter) var(--wc-ease) both; animation-delay: var(--d, 0s); }
  .wc-anim .wc-arc { animation: wc-draw var(--wc-ring) var(--wc-ease-ring) both; animation-delay: var(--d, .3s); }
  .wc-anim .wc-count { animation: wc-count var(--wc-count) var(--wc-ease) .25s both; }
  .wc-anim .wc-bar { transform-box: fill-box; transform-origin: 50% 100%;
    animation: wc-grow-y .6s var(--wc-ease) both; animation-delay: calc(var(--i, 0) * var(--wc-bar-stagger) + .25s); }
  .wc-anim .wc-refl { animation: wc-fade .5s ease-out .85s both; }
  .wc-anim .wc-pop { transform-box: fill-box; transform-origin: center; animation: wc-pop .45s cubic-bezier(.3,1.4,.5,1) 1.15s both; }
  .wc-anim .wc-line { animation: wc-draw 1.2s ease-out .2s both; }
  .wc-anim .wc-fill { animation: wc-grow-x 1s var(--wc-ease) both; animation-delay: var(--d, .2s); }
}
@keyframes wc-rise { from { opacity: 0; transform: translateY(12px); } to { opacity: 1; transform: none; } }
@keyframes wc-draw { from { stroke-dashoffset: 101; } to { stroke-dashoffset: 0; } }
@keyframes wc-count { from { --wc-n: 0; } }
@keyframes wc-grow-y { from { transform: scaleY(0); } }
@keyframes wc-grow-x { from { transform: scaleX(0); } }
@keyframes wc-fade { from { opacity: 0; } }
@keyframes wc-pop { from { opacity: 0; transform: scale(.3); } }
@media (prefers-reduced-motion: reduce) { *, *::before, *::after { animation: none !important; } }

/* ---------- dar ekranlar ---------- */
@media (max-width: 1200px) { .wc-mgrid { grid-template-columns: repeat(2, minmax(0, 1fr)); } .wc-decision { font-size: 24px; } }
@media (max-width: 900px) { .wc-tiles { grid-template-columns: repeat(2, minmax(0, 1fr)); } .wc-flow { grid-template-columns: 1fr; }
  .wc-step::after { display: none; } .wc-strip { grid-template-columns: repeat(7, minmax(0, 1fr)); } }
@media (max-width: 640px) {
  .block-container, [data-testid="stMainBlockContainer"] { padding: 3.8rem 1rem 1rem; }
  [data-testid="stColumn"]:has(div.st-key-card_chat) { position: static; }
  [data-testid="stLayoutWrapper"]:has(> div.st-key-wc_chat_log) { --wc-log: 60vh; }
  .wc-h1 { font-size: 26px; } .wc-decision { font-size: 22px; } div.st-key-card_coach { padding: 18px; }
  .wc-tiles, .wc-mgrid { gap: 10px; } .wc-mgrid { grid-template-columns: 1fr; } .wc-tv { font-size: 24px; }
  .wc-cal-head, .wc-cal-body { grid-template-columns: 34px repeat(7, minmax(0, 1fr)); column-gap: 3px; }
  .wc-cal-ev { padding: 3px 4px; font-size: 11px; } .wc-cal-ev small, .wc-cal-ev b .wc-ic { display: none; } .wc-cal-legend { margin-left: 0; }
}
</style>
"""


def inject():
    st.html(CSS.replace("__VARS__", css_vars()).replace("__CLOW__", COACH_STATUS["low"])
            .replace("__CMID__", COACH_STATUS["mid"]).replace("__CGOOD__", COACH_STATUS["good"]))

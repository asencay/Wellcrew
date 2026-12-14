# Changes in each sprint

What we built in each sprint, and what we changed after feedback. All screenshots use demo data ("ÖRNEK VERİ"), not real health data. They were taken on a test setup without the AI model running, so the chat shows "kural tabanlı", the rule-based backup the app uses when the model is off. On our PC the app runs Gemma 3 12B.

Board: https://github.com/users/asencay/projects/2 · Meeting notes: [meeting.md](meeting.md) · Feedback: [feedback.md](feedback.md)

## Sprint 1 (until 23 November)

**Goal:** a working prototype where a user types a workout or meal in Turkish and the logging agent saves it as structured data.

**What we built**
- A team of agents behind one coach. The head coach reads each message and passes it to the right agent (logging, recovery, training, nutrition, calendar, data). A safety agent checks every answer and plan.
- Logging workouts and meals from Turkish chat.
- Apple Health import and a daily iPhone sync.
- Morning check-in: a readiness score from HRV, resting heart rate and sleep. When it is low, the coach moves the hard workout by itself, with one-tap undo.
- Daily calorie and protein targets with meal ideas.
- We tried two local models (Ollama) with the same test messages and chose Gemma 3 12B.

| | Qwen 2.5 7B | Gemma 3 12B |
|---|---|---|
| Message type found correctly | 17/18 | 18/18 |
| Logged sentences fully correct | 91.7% | 100% |
| Emergency messages caught | 15/15 | 15/15 |
| Knowledge answers that passed our check | 2/4 | 4/4 |

![Today page in Sprint 1](images/sprint1-today.png)

![Chat with the coach in Sprint 1](images/sprint1-chat.png)

**Feedback and what we did**

| Feedback | What we did |
|---|---|
| Instructor (20 Oct): agents should take real actions, not only give advice. | The coach moves workouts in the calendar by itself, and every action can be undone. |
| Team meeting (21 Nov): the chat answers are not good enough. | Added the card "Try a stronger model for chat". |

## Sprint 2 (24 - 28 November)

**Goal:** a clearer app after a friend's feedback, fix the bugs we found, and plan the Google and AI work for Sprint 3.

**What we built**
- Four pages instead of one long dashboard: Bugün (today), Takvim (calendar), Kayıtlar (logs) and Ayarlar (settings).
- The coach's decision for the day is the first thing on Bugün, with Onayla (approve) and Geri al (undo). The chat is always open next to it.
- A week calendar that shows the workout the coach moved and its old time.
- Ayarlar > Ajanlar shows which agent did what in the last job.
- New light colors, and each health number has its own color.
- Fixed the bugs we found while testing.

![Bugün: readiness is low, so the coach moved the workout and added a light session](images/sprint2-today.png)

![Takvim: the moved workout and its old time](images/sprint2-calendar.png)

![Ayarlar > Ajanlar: what each agent did in the morning check](images/sprint2-agents.png)

**Feedback and what we did**

| Feedback | What we did |
|---|---|
| Team, trying the app (23 Nov): it was hard to find the chat, the logs and the calendar. | One page for each thing, and the chat always next to the coach card. |
| A friend who tried the app: it should be simpler and nicer to use. | Four pages, the coach in the center, a week calendar, visual logs and new colors. |

## Sprint 3 (29 November - 12 December)

**Goal:** connect Google Calendar and Google Tasks and improve the AI chat, so the app is close to its final version.

**What we built**
- The coach now gives clear answers to health, supplement and medicine questions instead of "I can't help". Answers come from our knowledge files and show the source. For medicine questions it gives no doses and ends with "Emin değilsen eczacına sor" (ask your pharmacist if you are not sure).
- Two new knowledge files: supplements and foods (protein powder, creatine, caffeine, kefir), and painkillers and sport.
- The AI settings the instructor asked for (temperature, top_k, top_p) are in one place in the code (wellcrew/config.py) and shown in Ayarlar > Sistem.
- We looked for a stronger AI for the chat and chose EVREN, the national AI platform (see Sprint 4).
- We checked and closed two older cards: learning from undone actions and the weekly training plan.

A real answer from our app (Gemma 3 12B on our PC, 29 Nov, demo data):

> **Question:** Preworkout ile parol beraber alsam sorun olur mu?
>
> **Coach:** Parol ve preworkout beraber almak genellikle sorun olmaz, ancak günde kafein toplamını dikkatlice izlemeniz gerekecek [3]. Preworkout ürünlerinin ana etkeni kafeindir ve günde 400 mg'ı geçmemeniz önerilir [1]. Preworkout alırken kafein içtiğinizi düşünün ve günde 400 mg'ı geçmemenizi sağlayın. Bu, uykuyu bozma ve huzursuzluk riskini azaltır [3]. Dikkatli olun ve günde kafein tüketimini takip edin. Emin değilsen eczacına sor.
>
> *Path: the safety agent checked the message, the head coach sent it to the training agent, the training agent used 3 parts from the knowledge base, and the safety agent checked the answer.*

![Ayarlar > Sistem: AI settings for each agent](images/sprint3-ai-settings.png)

**Moved to Sprint 4:** the Google Calendar and Google Tasks connection, the full "Why?" view, and putting the app code in this repo.

**Feedback and what we did**

| Feedback | What we did |
|---|---|
| Team, trying the chat (29 Nov): the coach would not answer health and supplement questions. | Clear answers with sources, and a pharmacist note for medicines. |
| Instructor (3 Dec): show temperature, top_k and top_p clearly in the code. Every project should produce a graph. | The settings are in config.py and in Ayarlar. The agent graph is a Sprint 4 card. |
| Instructor (10 Dec): follow the course examples, such as long-term memory. | Sprint 4 card: long-term memory like the course example. |
| Team and another friend (12 Dec): the design still looks boring. | Sprint 4 card: make the design livelier. |
| Team (12 Dec): the chat needs a stronger AI. | We chose EVREN. Sprint 4 card: move the AI chat to EVREN. |

## Sprint 4 (from 13 December)

**Goal:** move the AI chat to EVREN, the national AI platform, make the design livelier, and finish the last touches for the final demo.

**Why EVREN:** it gives open models through an API, on servers in Turkey, so the data stays in Turkey. We will keep the local model too and choose between them in Ayarlar.

**Cards**
- Move the AI chat to EVREN
- Pick the EVREN model with our test sentences
- Make the design livelier
- AI settings like the course example
- Show the agent graph in the app
- Long-term memory like the course example
- Prepare the final demo
- From Sprint 3: the Google Calendar and Google Tasks connection, the "Why?" view, and the app code in the repo

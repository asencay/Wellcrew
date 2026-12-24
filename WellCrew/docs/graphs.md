# The three agent graphs

Drawn from the code with `python scripts/draw_graphs.py` (LangGraph `draw_mermaid`).

## Chat: one message from the user

```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	safety_scan(safety_scan)
	emergency(emergency)
	router(router)
	agent(agent)
	tools(tools)
	safety_review(safety_review)
	why(why)
	injury(injury)
	meaning(meaning)
	insight(insight)
	data(data)
	log(log)
	checkin(checkin)
	food(food)
	question(question)
	plan(plan)
	small_talk(small_talk)
	__end__([<p>__end__</p>]):::last
	__start__ --> safety_scan;
	agent -.-> safety_review;
	agent -.-> tools;
	checkin -.-> agent;
	checkin -.-> safety_review;
	data --> safety_review;
	food --> safety_review;
	injury --> safety_review;
	insight --> safety_review;
	log --> safety_review;
	meaning --> safety_review;
	plan --> safety_review;
	question --> safety_review;
	router -.-> agent;
	router -.-> checkin;
	router -.-> data;
	router -.-> food;
	router -.-> injury;
	router -.-> insight;
	router -.-> log;
	router -.-> meaning;
	router -.-> plan;
	router -.-> question;
	router -.-> small_talk;
	router -.-> why;
	safety_scan -.-> emergency;
	safety_scan -.-> router;
	small_talk --> safety_review;
	tools --> agent;
	why --> safety_review;
	emergency --> __end__;
	safety_review --> __end__;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
```

## Morning check: runs by itself every morning

```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	measure(measure)
	decide(decide)
	act(act)
	check(check)
	notify(notify)
	__end__([<p>__end__</p>]):::last
	__start__ --> measure;
	act --> check;
	check --> notify;
	decide --> act;
	measure --> decide;
	notify --> __end__;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
```

## Weekly plan: runs by itself every Sunday

```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	look_back(look_back)
	plan_training(plan_training)
	plan_nutrition(plan_nutrition)
	safety_review(safety_review)
	schedule(schedule)
	shopping(shopping)
	summary_text(summary_text)
	__end__([<p>__end__</p>]):::last
	__start__ --> look_back;
	look_back --> plan_training;
	plan_nutrition --> safety_review;
	plan_training --> plan_nutrition;
	safety_review -.-> plan_training;
	safety_review -.-> schedule;
	schedule --> shopping;
	shopping --> summary_text;
	summary_text --> __end__;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
```

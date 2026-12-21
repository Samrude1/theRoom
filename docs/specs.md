# Projektispesifikaatio: Agent Room – Moniagenttinen keskustelu- ja benchmark-kotilabra

## 1. Projektin visio ja tavoite

**Agent Room** on paikallisesti ajettava moniagenttijärjestelmä ja benchmark-työkalu, jossa useat kielimallipohjaiset agentit ratkovat annettua ongelmaa keskustelemalla keskenään säädettävän määrän iteraatioita (esim. 3, 10 tai 100 kierrosta).

Järjestelmän kaksi päätavoitetta ovat:
1. **Emergentin dynamiikan ja aiheen evoluution tutkiminen:** Miten ratkaisu kehittyy iteraatioiden kasvaessa, miten eri malliperheet (esim. Qwen 3.8 Flash, Qwen 4, Kimi) keskustelevat keskenään ja tulevat "toimeen", sekä milloin esiintyy sykofantiaa (liian nopea yksimielisyys) tai tavoitteiden liukumaa (*goal drift*).
2. **Tarkka raakadatan seuranta ja mallien vertailu (Benchmarking):** Jokaisesta LLM-kutsusta kerätään atomiset telemetriatiedot (tokenit, reasoning-tokenit, välimuisti, tarkka USD-kustannus, latenssi, nopeus), jotta sama ongelma voidaan ajaa eri mallikokoonpanoilla ja vertailla tuloksia rinnakkain.

---

## 2. Teknologiapino ja riippuvuudet

* **Kieli:** Python 3.11+
* **Käyttöliittymä:** Gradio (uusin vakaa versio, hyödyntäen `yield`-pohjaista reaaliaikaista päivitystä ja Plotly- tai Gradio-graafeja)
* **LLM-rajapinta:** OpenRouter API (`openai`-Python-kirjaston `AsyncOpenAI` / `OpenAI` -client osoitteella `base_url="https://openrouter.ai/api/v1"`)
* **Tietomallit & validointi:** Pydantic v2
* **Tallennus:** SQLite (paikallinen `runs.db`) + JSONL- ja CSV-vienti raakadatalle
* **Konfiguraatio:** `.env`-tiedosto (`OPENROUTER_API_KEY`)

---

## 3. Projektin hakemistorakenne

```text
agent_room/
├── .env.example          # OPENROUTER_API_KEY=...
├── requirements.txt      # gradio, openai, pydantic, plotly, pandas, python-dotenv
├── config.py             # OpenRouter-asetukset, oletusmallit, vakiot
├── schemas.py            # Pydantic-skeemat (RunConfig, AgentConfig, Blackboard, TurnRecord)
├── telemetry.py          # SQLite-kerros, tallennus, kyselyt, CSV/JSONL-export
├── prompts.py            # System-promptit (Johtaja, Rekrytoija, Työntekijä, Haastaja)
├── engine.py             # Asynkroninen keskustelumoottori, Blackboard-hallinta, OpenRouter-kutsut
└── app.py                # Gradio-käyttöliittymä (3 päävälilehteä)

4. Ydinarkkitehtuuri ja toimintalogiikka
4.1. Tiimimoodit ja roolit
Järjestelmässä on kaksi käyttäjän valittavissa olevaa tiimimoodia:

Moodi A – Kiinteä tiimi (Benchmark-moodi): Käyttäjä määrittää kiinteän tiimin (esim. 1 Johtaja + 2 Analyytikkoa + 1 Haastaja) ja valitsee kullekin roolille oman OpenRouter-mallin. Tarkoitettu toistettaviin A/B-vertailuihin.

Moodi B – Dynaaminen tiimi (Johtaja kasaa): Kierros 0 on Rekrytointikierros. Johtaja lukee tehtävänannon ja luo lennosta 1–N asiantuntijaa (määrittää kullekin nimen, roolin, lyhyen system-promptin ja näkökulman). Käyttäjä asettaa kovan ylärajan (max_workers, esim. 2–5).

Kovakoodattu sääntö – Haastaja (Red Team):

Huoneessa on aina vähintään yksi Haastaja, riippumatta tiimimoodista.

Haastaja on järjestelmätasolla lukittu: Johtaja ei voi jättää sitä pois, muuttaa sen perusohjetta tai hiljentää sitä.

4.2. Kontekstinhallinta (Kestää 3–100 iteraatiota)
Raaka chattihistoria ei skaalaudu 100 iteraatioon. Järjestelmä käyttää Blackboard + Sliding Window -arkkitehtuuria:

Pinned Goal: Alkuperäinen tehtävänanto ja onnistumiskriteerit sisällytetään muuttumattomina jokaisen agentin kontekstiin joka kierroksella.

Blackboard (Shared State): Yhteinen strukturoitu työtila (current_solution, open_issues, resolved_decisions, key_assumptions), jota Johtaja päivittää jokaisen iteraation lopussa. Jokainen iteraatio tallennetaan omana snapshotinaan, jotta aiheen kehitystä voidaan kelata aikajanalla.

Sliding Window: Agentit näkevät raakana vain kuluvan iteraation keskustelun (sekä valinnaisesti edellisen iteraation tiivistelmän) + ajantasaisen Blackboardin.

4.3. Vapaa keskustelu vs. strukturoitu metadata
Työntekijöiden keskustelu on vapaata luonnollista kieltä: Agentit puhuvat keskenään luonnollisesti ja viittaavat toisiinsa nimellä, jotta eri mallien keskinäinen kemia ja vuorovaikutus on nähtävissä.

Strukturoitu metadata kerätään vain iteraation lopussa:

Haastaja palauttaa vapaan kritiikin lisäksi strukturoidun arvion: severity (kokonaisluku 1–5) ja verdict (REJECT | REVISE | APPROVE).

Johtaja palauttaa yhteenvedon lisäksi päivitetyn BlackboardState-objektin.

4.4. Yhden ajon elinkaari
Kierros 0 (Setup): Tallennetaan RunConfig tietokantaan. Jos dynaaminen moodi on päällä, Johtaja generoi työntekijäagentit (JSON-ulostulona).

Kierros i (1 → max_iterations):

Tarkista keskeytysliput (stop_requested, max_budget_usd saavutettu).

Jos käyttäjä on lähettänyt Human-in-the-Loop -viestin, injektoi se huoneen kontekstiin kierroksen alkuun.

Johtaja: Määrittelee kierroksen fokuksen Blackboardin ja edellisen kritiikin pohjalta.

Työntekijät: Keskustelevat vapaasti keskenään (säädettävä discussion_rounds_per_iteration, oletus 1–2 kierrosta) ja kehittävät ratkaisua.

Haastaja: Arvioi ehdotuksen, etsii loogiset aukot ja reunatapaukset, antaa severity (1–5) ja verdict.

Johtaja (Synteesi): Päivittää Blackboardin ja tallentaa kierroksen snapshotin.

Early Stopping (valinnainen asetus): Jos päällä ja Haastaja antaa APPROVE (ja severity <= 1), ajo voidaan päättää ennen max_iterations-rajaa.

Päättyminen: Päivitetään ajon kokonaistilastot SQLiteen (status: completed | stopped | budget_reached | error).

5. OpenRouter-integraatio ja telemetria
5.1. API-kutsu ja kustannusten luku
Käytetään OpenRouterin OpenAI-yhteensopivaa rajapintaa (https://openrouter.ai/api/v1).

OpenRouter palauttaa vastauksen usage-objektissa automaattisesti tarkat tiedot (Usage Accounting). Moottorin tulee parsia joka kutsusta:

prompt_tokens (int)

completion_tokens (int)

reasoning_tokens (int, esim. usage.completion_tokens_details.reasoning_tokens, oletus 0 jos puuttuu)

cached_tokens (int, esim. usage.prompt_tokens_details.cached_tokens, oletus 0 jos puuttuu)

cost_usd (float, OpenRouterin usage.cost -kenttä; fallback 0.0 jos puuttuu)

latency_ms (float, mitattu seinäkelloaika kutsun ympärillä)

tokens_per_sec (float, completion_tokens / (latency_ms / 1000))

Jos malli palauttaa erillisen päättelyketjun (reasoning / reasoning_content), se tallennetaan omaan kenttäänsä eikä sekoiteta lopulliseen puheenvuoroon.

5.2. Mallivalikoima
Käyttöliittymässä tulee olla esitäytetty pikavalintalista kevyille ja kustannustehokkaille malleille (sekä vapaa tekstisyöttö mille tahansa OpenRouter model ID:lle):

qwen/qwen3.8-flash (ja muut uudet Qwen-variantit vapaasti syötettävissä)

moonshotai/kimi-k2.7-code (sekä muut Kimi-mallit)

google/gemini-2.5-flash

deepseek/deepseek-chat

Mahdollisuus hakea tai syöttää vapaasti mikä tahansa OpenRouterin mallitunniste (esim. tulevat Qwen 4 -mallit).

6. Tietomallit (Pydantic & SQLite)
6.1. Keskeiset Pydantic-skeemat (schemas.py)
Python
class AgentConfig(BaseModel):
    name: str
    role: Literal["leader", "worker", "challenger"]
    model_id: str
    system_prompt: str
    temperature: float = 0.7

class BlackboardState(BaseModel):
    iteration: int
    current_solution: str
    open_issues: list[str]
    resolved_decisions: list[str]
    key_assumptions: list[str]

class ChallengerEvaluation(BaseModel):
    critique: str
    severity: int  # 1 (pieni) - 5 (kriittinen)
    verdict: Literal["REJECT", "REVISE", "APPROVE"]

class TurnRecord(BaseModel):
    id: str
    run_id: str
    timestamp: str
    iteration: int
    turn_index: int
    agent_name: str
    role: str
    model_id: str
    raw_output: str
    reasoning_content: str | None = None
    prompt_tokens: int = 0
    completion_tokens: int = 0
    reasoning_tokens: int = 0
    cached_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: float = 0.0
    tokens_per_sec: float = 0.0
    challenger_severity: int | None = None
    challenger_verdict: str | None = None
6.2. SQLite-tietokantataulut (telemetry.py)
runs: run_id (PK), created_at, name / tag, problem_statement, success_criteria, team_mode, max_iterations, max_budget_usd, config_json, status, total_cost_usd, total_tokens, completed_iterations.

turns: Kaikki TurnRecord-kentät + input_messages_json (täysi toistettavuus).

blackboard_snapshots: run_id, iteration, state_json, created_at.

Lisäksi telemetry.py tarjoaa funktiot:

export_run_jsonl(run_id) -> palauttaa tiedostopolun täydelle raakadatalle.

export_run_csv(run_id) -> palauttaa taulukkomuotoisen CSV:n (ilman pitkiä viestitekstejä tai valinnaisesti niiden kanssa) helppoon analytiikkaan.

7. Gradio-käyttöliittymän spesifikaatio (app.py)
Käyttöliittymä rakennetaan kolmeen selkeään välilehteen (gr.Tabs):

Välilehti 1: Live-huone (Ohjaus & Keskustelu)
Vasen sarake (Ohjauspaneeli):

Ajon nimi / tagi (esim. "Qwen3.8 vs Kimi - Testi 1").

Tehtävänanto (Textbox) + valinnaiset onnistumiskriteerit.

Tiimimoodi (Radio: Kiinteä / Johtaja kasaa) + max_workers -slideri.

Mallivalitsimet (vapaasti muokattavat Dropdownit) per rooli: Johtaja, Työntekijä 1, Työntekijä 2, Haastaja.

Iteraatiot (Slider / Number: 1–100), Budjettikatto USD (Number, esim. 0.50), Early Stopping (Checkbox).

Napit: Käynnistä, Pysäytä / Keskeytä.

Human-in-the-Loop: Tekstikenttä + nappi "Heitä viesti huoneeseen" (injektoi käyttäjän ohjauksen seuraavaan kierrokseen).

Oikea / Keskisarake (Live-näkymä):

Ala-välilehti A – Live-keskustelu: Reaaliajassa päivittyvä syöte. Jokainen puheenvuoro näyttää roolin, nimen, mallin, kierroksen ja kustannuksen. Jos reasoning_content on olemassa, se renderöidään suljetun <details><summary>Näytä päättelyketju</summary>...</details> -lohkon sisään.

Ala-välilehti B – Blackboard & Aikajana: Näyttää yhteisen työtilan. Yläreunassa Iteraatio-slideri (1 → N), jolla käyttäjä voi kelata Blackboardin tilaa taakse- ja eteenpäin nähdäkseen aiheen evoluution.

Välilehti 2: Live-telemetria & Analytiikka
KPI-kortit (päivittyvät reaaliajassa):

Kokonaiskustannus ($0.0000) & arvioitu loppuhinta

Tokenit yhteensä (eriteltynä: Input / Output / Reasoning / Cached)

Keskimääräinen latenssi (ms) ja nopeus (tok/s)

Nykyinen iteraatio & Haastajan viimeisin severity

Plotly-graafit:

Tokenit per iteraatio (Stacked Bar/Line: Input, Output, Reasoning) – näyttää pysyykö konteksti kurissa.

Haastajan pulssi (severity 1–5) yli iteraatioiden – paljastaa sykofantian, junnaamisen tai goal driftin.

Kustannus ja latenssi per agentti / malli – näyttää mikä rooli tai malli kuluttaa eniten resursseja.

Välilehti 3: Benchmark & Ajojen vertailu (Compare Runs)
Monivalinta (Dropdown / CheckboxGroup) aiemmista SQLiteen tallennetuista ajoista (valitse 2–3 ajoa).

Vertailutaulukko (Dataframe): Ajon nimi, mallit, iteraatiot, kokonaishinta ($), tokenit yhteensä, keskimääräinen tok/s, lopullinen verdict.

Vertailugraafi: Valittujen ajojen severity-käyrät ja kumulatiiviset kustannukset samassa koordinaatistossa.

Lopputulosten vertailu: Valittujen ajojen lopulliset Blackboard-ratkaisut rinnakkain Markdown-sarakkeissa.

Vientinapit: Export CSV ja Export JSONL valitulle ajolle.

8. System-promptien suunnitteluperiaatteet (prompts.py)
Johtaja (Leader): Pitää huoneen fokuksessa alkuperäisessä tehtävässä (Pinned Goal), jakaa seuraavan kierroksen painopisteen ja tiivistää tulokset Blackboardiin. Ei saa ohittaa Haastajan kriittisiä huomioita.

Työntekijät (Workers): Rohkaistaan luonnolliseen, rakentavaan mutta itsenäiseen keskusteluun muiden agenttien kanssa. Kiinteässä moodissa annetaan toisiaan täydentävät roolit (esim. Arkkitehti/Strategi vs. Pragmatisti/Toteuttaja).

Haastaja (Challenger / Red Team): Ainoa tehtävä on etsiä loogisia aukkoja, piilo-oletuksia, reunatapauksia ja toteutusriskejä. Ohjeistetaan välttämään turhaa kehumista (anti-sycophancy): jos ratkaisussa on puutteita, severity tulee asettaa realistisesti (3–5) ja vaatia konkreettinen korjaus.

9. Toteutussuunnitelma rakentavalle agenttitiimille
Toteuta projekti tässä järjestyksessä ja varmista jokaisen vaiheen toimivuus ennen seuraavaan siirtymistä:

Vaihe 1 – Perusta ja skeemat: Luo requirements.txt, .env.example, config.py ja schemas.py.

Vaihe 2 – Telemetriakerros: Toteuta telemetry.py (SQLite-skeeman alustus, save_run, save_turn, save_blackboard, list_runs, get_run_details, export_run_csv, export_run_jsonl).

Vaihe 3 – Promptit ja moottori: Toteuta prompts.py ja engine.py. Toteuta asynkroninen OpenRouter-kutsu, joka parsii luotettavasti usage-kentät (ml. cost, reasoning_tokens, cached_tokens) ja käsittelee virheet/timeoutit kaatumatta. Toteuta keskustelulooppi generaattorina (async def run_room(...)), joka yieldaa päivitystapahtumia Gradio-UI:lle jokaisen puheenvuoron jälkeen.

Vaihe 4 – Gradio UI: Toteuta app.py kaikilla kolmella välilehdellä (Live-huone + iteraatioslideri, Live-telemetria + Plotly-graafit, Benchmark-vertailu + exportit). Varmista, että Stop-nappi ja Human-in-the-Loop -viestin syöttö toimivat kesken ajon.

Vaihe 5 – Savutesti: Testaa sovelluksen käynnistyminen, tietokannan luonti ja vähintään 2 iteraation ajo kahdella eri mallilla (sekä kiinteässä että dynaamisessa tiimimoodissa), ja tarkista että vertailuvälilehti ja CSV/JSONL-export toimivat.
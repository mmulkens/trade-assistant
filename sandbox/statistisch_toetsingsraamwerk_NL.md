# Statistisch toetsingsraamwerk voor handelsstrategieën

**De theorie van Timothy Masters (permutatietoetsen) en het raamwerk dat we ervoor bouwen**

Dit document legt uit *waarom* onze vorige studies niets opleverden, welke statistiek daar
iets aan doet, en hoe we die statistiek in dit project inbouwen. Het is bedoeld als
naslagwerk — je hoeft het niet in één keer te lezen. Deel 1 en 2 zijn de theorie, deel 3 de
vier stappen, deel 4 de concrete bouwplannen, deel 5 de beslissingen die ik nog van jou
nodig heb.

Verwante documenten: `walk_forward/sim_results/benchmark_momentum_study_2026-07.md`
(momentum), `marubozu_macd_study_2026-08.md` (het candlestick-patroon), `sandbox/README.md`
(survivorship-reconstructie).

---

## Deel 1 — Het probleem

### 1.1 Een mooie backtest bewijst niets

Stel: je test 500 parameter-combinaties van een strategie op 13 jaar koersdata. De beste
combinatie levert 18% per jaar op. Voelt sterk.

Maar bedenk wat je eigenlijk gedaan hebt: je hebt 500 keer gekeken en de beste uitgekozen.
Zelfs als *geen enkele* van die 500 combinaties echte voorspellende kracht heeft, is de
best presterende van 500 willekeurige trekkingen per definitie behoorlijk goed. Dat is geen
edge, dat is de statistiek van "de beste van veel pogingen".

Dit heet **data-mining bias** (zoekbias, of optimalisatiebias). Het is geen randverschijnsel
maar meestal de *grootste* enkele component in een backtestresultaat.

### 1.2 Onze eigen voorbeelden

Twee keer eerder zijn we hier ingelopen — het is nuttig om te zien hoe het er in de praktijk
uitziet:

| studie | wat het leek | wat het was |
|---|---|---|
| Momentum ("follow the leader") | +38,6% excess rendement t.o.v. gelijkgewogen mand | Survivorship: we hielden alleen aandelen die vandaag nog bestaan. Na point-in-time reconstructie: **−2,7%**. |
| Marubozu + 1:2 bracket | +0,49% per trade, positieve verwachtingswaarde | Marktdrift over 11 dagen blootstelling. Dezelfde bracket op **willekeurige datums**: +0,58%. Gewoon 11 dagen long zitten: +0,51%. |

In beide gevallen was het getal echt — de interpretatie was fout. Het rendement kwam niet
uit de strategie maar uit iets anders (overlevende aandelen, of simpelweg in de markt zitten).

### 1.3 Waarom een gewone t-toets hier niet werkt

De klassieke statistiek die je op school leert (t-toets, normale verdeling) gaat uit van
aannames die op financiële data allemaal sneuvelen:

- **Rendementen zijn niet normaal verdeeld** — dikke staarten, extreme dagen komen veel
  vaker voor dan de normale verdeling voorspelt.
- **Rendementen zijn niet onafhankelijk** — er zit seriële afhankelijkheid in (trends,
  mean reversion), en volatiliteit clustert (rustige periodes, wilde periodes).
- **Overlappende trades** — als je posities elkaar overlappen, zijn de waarnemingen niet
  onafhankelijk en is de standaardfout die de t-toets berekent te klein.
- **En vooral: de t-toets weet niets van je zoektocht.** Hij toetst het resultaat dat je hem
  voorlegt, niet het feit dat je 500 varianten geprobeerd hebt voordat je deze koos.

Dat laatste is fataal. Elke toets die de *selectie* niet meeneemt, meet het verkeerde.

---

## Deel 2 — De theorie: permutatietoetsen

### 2.1 Het basisidee

Een permutatietoets werkt zonder aannames over verdelingen. In plaats van een theoretische
kansverdeling te gebruiken, **bouw je de vergelijkingsverdeling zelf** uit je eigen data.

Het recept:

1. Meet de prestatie van je strategie op de echte data. Noem dat `P_echt`.
2. Vernietig in de data precies datgene waarvan de strategie beweert dat ze het uitbuit —
   in ons geval de **volgorde in de tijd** — maar laat alle andere eigenschappen intact.
3. Draai de hele strategie opnieuw op die verminkte data. Dat geeft `P_nep,1`.
4. Herhaal dat 200 tot 1000 keer met steeds een andere hussel: `P_nep,1 … P_nep,n`.
5. Kijk waar `P_echt` ligt in die verdeling van neppe resultaten.

Als `P_echt` gewoon middenin de wolk nep-resultaten ligt, dan is er niets bijzonders aan de
echte volgorde van de koersen — je strategie doet het op echte data net zo goed als op ruis.

Dit is exact wat ik in de Marubozu-studie ad hoc deed met de "common-shift" toets. Masters'
methode is de systematische, correcte versie ervan.

### 2.2 De nulhypothese — wat toetsen we precies?

Dit is de kern, en het loont om er even bij stil te staan.

> **H₀: De volgorde van de bars in de koersreeks bevat geen informatie die de regels van
> deze strategie kunnen uitbuiten.**

Anders gezegd: onder H₀ is de koersreeks *verwisselbaar* (exchangeable). Elke andere
volgorde van dezelfde bars was even waarschijnlijk geweest. Als dat waar is, dan is de
prestatie op de échte volgorde niets anders dan één willekeurige trekking uit de verdeling
van prestaties op alle mogelijke volgordes.

De toets vraagt dus: **is de echte volgorde bijzonder, of is ze een doorsnee trekking?**

### 2.3 Hoe je een koersreeks permuteert

Je kunt niet zomaar de koersen door elkaar husselen — dan krijg je een onzinreeks die van
€100 naar €12 naar €340 springt. Je moet de *bewegingen* husselen, niet de niveaus.

Masters' aanpak (bar permutation) ontleedt elke bar in vier logaritmische componenten:

```
r_o[i] = log(open[i])  − log(close[i−1])     de opening-gap t.o.v. gisteren
r_h[i] = log(high[i])  − log(open[i])        hoe ver omhoog binnen de dag
r_l[i] = log(low[i])   − log(open[i])        hoe ver omlaag binnen de dag
r_c[i] = log(close[i]) − log(open[i])        het lichaam van de candle
```

Vervolgens hussel je:

- de reeks **gaps** `r_o` met één permutatie, en
- het **drietal** `(r_h, r_l, r_c)` als één geheel met een andere permutatie.

> **Belangrijk:** het drietal moet als eenheid mee. Hussel je `r_h`, `r_l` en `r_c` los van
> elkaar, dan krijg je onmogelijke bars waarbij de high onder de close ligt. Zo'n reeks is
> geen geldige nepwereld en de toets is dan waardeloos.

Daarna bouw je de reeks weer cumulatief op vanaf de echte startprijs:

```
open[i]  = close[i−1] · exp(r_o[π₁(i)])
high[i]  = open[i]    · exp(r_h[π₂(i)])
low[i]   = open[i]    · exp(r_l[π₂(i)])
close[i] = open[i]    · exp(r_c[π₂(i)])
```

**Wat blijft behouden:** de verdeling van dagbewegingen, van gaps, van candle-vormen, van
ranges. De nepreeks ziet er statistisch uit als een echte aandelenkoers.

**Wat wordt vernietigd:** trends, momentum, mean reversion, volatiliteitsclustering,
seizoenseffecten — kortom alle structuur in de tijd. Precies het materiaal waar elke
technische strategie op leeft.

### 2.4 De belangrijkste eigenschap: de drift blijft exact behouden

Dit verdient een eigen paragraaf, want het is de reden dat deze methode ons probleem oplost.

Het totale log-rendement over de hele periode is de som van alle `r_o[i] + r_c[i]`. Husselen
verandert de *volgorde* van die getallen, maar niet de *verzameling* — en dus ook niet hun
som. **De nepreeks eindigt op exact dezelfde koers als de echte reeks.**

Gevolg: een strategie die simpelweg veel long zit, scoort op de nepdata net zo goed als op
de echte data. Ze krijgt automatisch p ≈ 0,5 en wordt correct verworpen.

> Was dit raamwerk er geweest, dan had de Marubozu-bracket meteen p ≈ 0,5 gegeven. Ik heb
> daar handmatig drie controles voor moeten bouwen (geometrie-gematchte nulverdeling,
> buy-and-hold-kolom, Marubozu-zonder-MACD) om tot dezelfde conclusie te komen.

### 2.5 De p-waarde

De p-waarde is simpelweg het aandeel nep-resultaten dat minstens zo goed was als het echte:

```
p = (1 + aantal permutaties met P_nep ≥ P_echt) / (1 + n)
```

De `+1` boven en onder is geen slordigheid maar noodzakelijk: hij zorgt dat p nooit exact 0
kan worden (wat een onmogelijke bewering zou zijn met eindig veel permutaties) en maakt de
toets formeel geldig.

**Interpretatie:** p = 0,03 betekent "als de strategie geen echte kracht heeft, zou ik dit
resultaat of beter in 3% van de gevallen door toeval zien".

**Resolutie:** met n permutaties is de kleinst mogelijke p-waarde `1/(n+1)`. Met 200
permutaties kun je dus niet lager komen dan ≈ 0,005. Voor screening is 200 genoeg; voor een
strategie die je serieus overweegt, draai je er 1000.

### 2.6 De cruciale regel: heroptimaliseer binnen elke permutatie

Dit is de fout die vrijwel iedereen maakt, en zonder deze regel toetst het hele raamwerk
niets.

**Fout:**
1. Optimaliseer 500 parameter-combinaties op de echte data → beste = combinatie #237.
2. Draai combinatie #237 op 200 permutaties.
3. Vergelijk.

**Goed:**
1. Optimaliseer 500 combinaties op de echte data → beste score `P_echt`.
2. Voor elke permutatie: optimaliseer **opnieuw alle 500 combinaties** op die nepdata, en
   neem daarvan de beste score `P_nep,k`.
3. Vergelijk `P_echt` met de verdeling van beste-scores.

Waarom? Omdat je niet wil weten "is combinatie #237 goed", maar **"is het bijzonder dat mijn
zoektocht over 500 combinaties iets van dit kaliber opleverde?"**. Ook op pure ruis levert
een zoektocht over 500 combinaties een mooie winnaar op. Alleen door de hele zoektocht in de
nepwereld te herhalen meet je hoe mooi die winnaar dáár is.

Dit is meteen de reden dat het rekenbudget zo zwaar weegt: 200 permutaties × 500
combinaties = 100.000 backtests. Zie §4.1.

### 2.7 Wat de toets wél en niet aantoont

**Wel:** dat er in de echte volgorde van de koersen exploiteerbare structuur zit die jouw
regels oppikken, méér dan je door zoeken op ruis zou vinden.

**Niet:**

- **Niet dat jouw verklaring klopt.** De permutatie vernietigt *alle* tijdstructuur. Slaag je,
  dan weet je dat je iets in de tijdstructuur oppikt — niet noodzakelijk het mechanisme dat je
  in gedachten had.
- **Niet dat het in de toekomst blijft werken.** Regimewissels vallen buiten het bestek
  (daarvoor dienen stap 3 en 4).
- **Niet dat het na kosten winstgevend is.** Dat is een aparte vraag.
- **Niet dat je universum eerlijk is.** Survivorship bias overleeft de permutatie moeiteloos,
  want die zit in de *keuze van tickers*, niet in de volgorde van de bars.

---

## Deel 3 — De vier stappen

De vier stappen zijn opeenvolgende poorten. Zak je voor een poort, dan is de strategiefamilie
dood — je gaat níet sleutelen en opnieuw proberen (zie §4.6).

### Stap 1 — In-Sample Excellence

**Wat:** verdeel je data in een in-sample deel (bv. 2013-2020) en een out-of-sample deel
(2021-2026). Raak het OOS-deel voorlopig niet aan. Optimaliseer de parameters op in-sample
en kijk of de beste variant überhaupt goed presteert.

**Waarom:** een goedkope zeef. Is de strategie zelfs mét de voordelen van optimalisatie op
bekende data niet goed, dan is verder toetsen zonde van de tijd.

**De valkuil:** denken dat een goed in-sample resultaat bewijs is. Het is **geen** bewijs —
het is een *voorwaarde*. Deze stap heeft geen enkele statistische betekenis.

### Stap 2 — In-Sample Permutation Test

**Wat:** de toets uit deel 2, toegepast op het in-sample deel. Permuteer het in-sample deel
(laat een aanloopperiode vóór de start intact, zodat indicatoren kunnen "opwarmen"),
heroptimaliseer volledig, en vergelijk.

**Waarom:** dit meet **data-mining bias**. Het antwoord op de vraag: "had ik dit resultaat ook
gevonden door net zo hard te zoeken in ruis?"

**De valkuil:** niet heroptimaliseren binnen elke permutatie (§2.6). En: het in-sample deel
permuteren maar de aanloopdata vergeten, waardoor je indicatoren op onzin starten.

**Dit is de belangrijkste stap.** De meeste strategieën sterven hier, en terecht.

### Stap 3 — Walk Forward Test

**Wat:** optimaliseer op een venster (bv. 4 jaar), handel de volgende periode (bv. 6 maanden)
met die parameters, schuif het venster op, herhaal. Plak alle out-of-sample stukjes aan
elkaar tot één equity-curve die volledig uit ongeziene data bestaat.

**Waarom:** dit toetst **parameterstabiliteit**. Een strategie kan echte structuur oppikken
(stap 2 gehaald) en toch onbruikbaar zijn omdat de optimale parameters elk jaar ergens anders
liggen. Precies ons 2013-2019 versus 2020-2026 probleem uit de Marubozu-studie.

**De valkuil:** het OOS-venster gebruiken, het resultaat zien, iets bijstellen en opnieuw
draaien. Vanaf dat moment is het OOS-venster in-sample geworden en heb je jezelf voor de gek
gehouden.

### Stap 4 — Walk Forward Permutation Test

**Wat:** de hele walk-forward procedure — inclusief alle heroptimalisaties — herhaald op
gepermuteerde data. Belangrijk detail: **het eerste trainingsvenster blijft echt**, alleen
alles daarna wordt gepermuteerd.

**Waarom:** ook een walk-forward resultaat kan geluk zijn. Deze stap geeft er een p-waarde
aan. Het is de zwaarste toets in het raamwerk: hij meet of de *complete procedure* — data,
optimalisatie, herbalancering, alles — beter presteert dan dezelfde procedure op ruis.

**De valkuil:** ook de trainingsdata permuteren. Dan vergelijk je appels met peren, want in de
echte run had de eerste optimalisatie wél echte data.

### Overzicht

| stap | vangt | uitkomst | rekenkost |
|---|---|---|---|
| 1. In-sample excellence | niets (zeef) | ja/nee | 1 × optimalisatie |
| 2. In-sample permutatie | data-mining bias | p-waarde | n × optimalisatie |
| 3. Walk forward | parameterinstabiliteit | OOS equity-curve | 1 × walk-forward |
| 4. Walk forward permutatie | geluk in de walk-forward | p-waarde | n × walk-forward |

---

## Deel 4 — Het raamwerk voor ons project

### 4.1 Twee lagen — anders is het rekenkundig onmogelijk

Stap 2 kost `n_permutaties × n_combinaties × één backtest`. Bij 200 × 500 = **100.000
backtests**. Stap 4 vermenigvuldigt dat nog eens met het aantal vensters.

`WalkForwardRunner` kan die motor niet zijn. Die doet positiebeheer, de risk layer, ranking en
SQLite-schrijfacties, en kost seconden per run. Dat is drie tot vijf grootteordes te traag.
Daarom splitsen we:

**Laag 1 — de statistische motor (nieuw).**
Gevectoriseerd: `signalen → dagelijkse rendementenreeks → maatstaf`. Geen positiebeheer, geen
risk layer, geen database, geen logging. Doel: ~1 ms per backtest. Hierop draaien alle vier de
stappen. Jouw bestaande `gates()` / `evaluate_series` snelpad is precies het juiste voorbeeld.

**Laag 2 — de realiteitstoets (bestaand).**
Wat alle vier de stappen overleeft, gaat **één keer** door `WalkForwardRunner` met echt
positiebeheer, kosten en kapitaalbeperkingen.

Laag 1 beantwoordt "zit er signaal in". Laag 2 beantwoordt "kunnen we het oogsten". Die twee
door elkaar halen is wat dit soort raamwerken onbruikbaar traag maakt.

### 4.2 Modulestructuur

```
utils/permute.py              # pure wiskunde, geen IO — zelfde opzet als utils/pm_math.py
                              #   permute_bars(df, start_idx, seed)
                              #   permute_panel(frames, start_idx, seed)   <- gesynchroniseerd
sandbox/framework/
    spec.py                   # StrategySpec: param_space + signals(data, **params) -> posities
    engine.py                 # posities -> dagrendementen -> maatstaf (Sharpe / profit factor)
    steps.py                  # optimize / is_mcpt / walk_forward / wf_mcpt
    report.py                 # verdict-tabel met de vier stappen
    registry.py               # logboek van élke geteste strategie + p-waarden
    strategies/               # plugbare strategiedefinities
```

`utils/permute.py` hoort in `utils/` omdat het pure, herbruikbare wiskunde is — dezelfde
redenering als bij `utils/pm_math.py`. De rest is onderzoek en hoort in `sandbox/`.

### 4.3 Het strategiecontract

Dit is het hefboompunt. Als een strategie niet meer is dan:

```python
param_space = {"lookback": [20, 50, 100], "threshold": [0.5, 1.0, 1.5]}

def signals(data, lookback, threshold) -> np.ndarray:   # posities per bar: 0/1 (of -1/0/1)
    ...
```

…dan wordt een nieuw idee toetsen: ~20 regels schrijven en één commando draaien. **Dat is het
hele punt van de investering** — niet dit ene raamwerk, maar dat elk volgend idee goedkoop
wordt om eerlijk te toetsen.

Harde eis aan `signals()`: de positie voor bar *i* mag uitsluitend afhangen van data tot en
met bar *i*. Eén verschoven index en het hele raamwerk meet look-ahead in plaats van edge.

### 4.4 Multi-asset: gesynchroniseerde permutatie

De meeste implementaties hiervan (ook die in de video's) zijn single-asset. De onze kan dat
niet zijn, en daar zit een specifiek gevaar:

> **Permuteer je elke ticker onafhankelijk, dan vernietig je de dwarsdoorsnede-correlatie.**
> De nepwereld wordt dan veel beter spreidbaar dan de echte wereld, de nulverdeling wordt te
> smal, en middelmatige strategieën lijken significant.

Dat is exact dezelfde fout die ik in de Marubozu-studie moest vermijden: onze signalen vuren
op 2,2 namen tegelijk op marktbrede dagen.

**Oplossing:** één husselindex voor álle tickers tegelijk. Gepermuteerde dag *k* neemt bar
π(k) uit iedere naam. Marktfactor en onderlinge correlatie blijven staan, tijdstructuur niet.

### 4.5 IJking — eerst bewijzen dat het raamwerk zelf klopt

Niet onderhandelbaar, en goedkoop. Twee strategieën waarvan we het antwoord al kennen:

| ijkgeval | verwachting | wat het bewijst |
|---|---|---|
| **Marubozu-patroon** (bekende nul) | p ≈ 0,5 bij stap 2 | Komt er een lage p uit, dan is het raamwerk kapot. |
| **200d-SMA trendfilter** (bekende kandidaat) | zou moeten slagen | Trendpersistentie is echte tijdstructuur, en permutatie vernietigt precies dat. Zakt dit, dan vernietigen we te veel. |

Dat paar zet het raamwerk aan beide kanten klem. Dit bouwen we vóór er ook maar één nieuw
idee doorheen gaat.

### 4.6 Het register en de disciplineregel

De p-waarden zijn alleen eerlijk als we bijhouden hoe vaak we geschoten hebben. We hebben al
vier families getest: VCP, momentum, blended-rank momentum, en het Marubozu-patroon. Bij
α = 0,05 en vier pogingen is de kans op minstens één vals positief al ongeveer 1 op 5.

Vandaar `registry.py`: een append-only logboek van elke geteste familie met haar p-waarden,
zodat we onze drempel kunnen aanpassen aan het aantal pogingen dat we werkelijk gedaan hebben.

En de harde regel:

> **Zakt een familie voor stap 2, dan is ze dood. Niet bijstellen en opnieuw toetsen.**

Opnieuw toetsen ná het zien van het resultaat is precies de bias die het raamwerk moet meten.
Wie dat doet, bouwt een dure machine om zichzelf mee voor de gek te houden.

### 4.7 Wat dit raamwerk NIET oplost

Belangrijk, zodat we het niet te veel vertrouwen:

- **Survivorship bias** — permutatie is er blind voor. Alleen het point-in-time werk in
  `sandbox/` pakt dat aan.
- **Look-ahead in data of indicatoren** — moet apart gecontroleerd worden (zie §4.3).
- **Transactiekosten, spread, belasting** — de taak van laag 2.
- **Regimewissels** — stap 3 vangt een deel, maar een strategie kan de walk-forward halen en
  toch een post-2020 artefact zijn.

---

## Deel 5 — De vier beslissingen (beantwoord)

1. **Single-asset eerst.** We beginnen op `^GSPC` — ~100× goedkoper, en precies waar onze
   enige overlevende kandidaat (trendvolgen) zit. Maar `permute.py` wordt meteen geschikt
   gemaakt voor **zowel één DataFrame als een lijst/dict van DataFrames**, zodat het
   panel-pad er al is wanneer we het nodig hebben. Bij een lijst gebruikt hij automatisch
   één gedeelde husselindex over alle frames (§4.4).

2. **Profit factor als optimalisatiemaatstaf.**
   *Over de risicovrije rente, voor het geval we Sharpe erbij rapporteren:* in laag 1 nemen we
   **rf = 0**. Reden: de toets vergelijkt echte met gepermuteerde data onder identieke
   behandeling, dus een constante rf verschuift beide even hard en voegt alleen ruis toe. Bij
   profit factor speelt hij sowieso niet mee.
   Waar rf **wél** uitmaakt is de vergelijking met buy-and-hold voor een strategie die veel in
   cash zit — Strategy C zat ~60% van de tijd aan de kant. Daar rekenen we met de werkelijke
   EUR-cashrente (ECB-depositorente / 3M Euribor): ~0% in 2013-2022, 4% in 2023-24, ~2% nu.
   60% van de tijd tegen 4% is ~2,4%/jaar die je gratis kreeg — dat is geen detail. **Dat hoort
   in laag 2**, samen met kosten en belasting.

3. **200 permutaties om te screenen, 1000 om een overlever te bevestigen.**

4. **Laag 1 krijgt een eigen lichte walk-forward.** `walk_forward/` blijft strikt de laag-2
   bevestiging. Wat dubbeling, maar de bestaande runner in een lus van 100.000 iteraties
   trekken werkt niet.

**Bouwvolgorde:** `utils/permute.py` + de twee ijkstrategieën eerst. Pas als het raamwerk
aantoonbaar de trendfilter goedkeurt en het Marubozu-patroon afkeurt, voeren we er nieuwe
ideeën aan.

---

## Deel 6 — Hoe een strategie er in de praktijk uitziet

Dit deel beantwoordt de vraag: *waar blijven mijn instapregels, stops en het aantal trades in
dit statistische verhaal?*

### 6.1 Het principe

> **Alles wat de P&L bepaalt, moet binnen de functie zitten die de data krijgt.**

De toets betekent alleen iets als de gepermuteerde run de **volledige beslissingsketen**
opnieuw afleidt uit de gepermuteerde bars. Niets mag uit de echte wereld meeliften.

| moet ERIN (wordt opnieuw afgeleid per permutatie) | blijft ERBUITEN (identiek voor echt en nep) |
|---|---|
| signaalvoorwaarde | het parameterrooster |
| ordertype en fill-logica | de maatstaf |
| stop / target / timeout | de train/test-grens |
| positiegrootte | het kostenmodel |

### 6.2 Het contract

Daarom is het contract niet "geef me een koop/verkoop-vlag" maar:

```python
def simulate(data, **params) -> np.ndarray      # dagelijkse rendementen van de strategie
```

De strategie simuleert zichzelf en levert een rendementenreeks; de motor rekent daar alleen
de maatstaf op uit. Voor een simpele "long als X"-strategie is dat gewoon
`positie * dagrendement`. Voor een bracket-strategie draait daarbinnen de stop/target-race —
die schrijven we één keer als herbruikbare helper, zodat elke bracket-strategie hem erft.

### 6.3 Uitgewerkt voorbeeld

**Strategie:** koop op elke bullish marubozu met body ≥ B en MACD < 0; instap = buy-stop op de
marubozu-close; stop op X% onder instap; exit na H dagen.
**Rooster:** B ∈ {0,6 0,7 0,8 0,9} × H ∈ {5 10 20} × X ∈ {2 3 5} = **36 combinaties**.

**Stap 1 — in-sample (2013-2020, echte data).** Draai alle 36 combinaties; elk levert een
dagrendementenreeks en dus één profit factor. Beste: B=0,7 · H=10 · X=3 → **PF 1,42**, 87
trades. Goed genoeg om door te gaan? Zo niet: stoppen. Hier zit nog geen statistiek.

**Stap 2 — in-sample permutatie.** Permutatie 1: hussel 2013-2020 (aanloopdata blijft echt).
De marubozu-bars staan nu op andere datums — het zijn er bijvoorbeeld 94 in plaats van 87.
Draai **alle 36 combinaties opnieuw** op deze nepdata. Beste: PF 1,31 — en dat is misschien
B=0,9 · H=20 · X=5, een heel andere combinatie. Dat geeft niet.

Herhaal 200×: {1,31 · 1,19 · 1,44 · 1,22 · …}. Stel dat er 38 ≥ 1,42 zijn:

```
p = (1 + 38) / (1 + 200) = 0,194        → gezakt
```

Drie dingen om op te merken:

- **Het aantal trades varieert mee** over de permutaties (87 → 94 → 81 → …). Bedoeling, geen bug.
- **De gekozen parameters variëren mee.** We vergelijken beste-tegen-beste, niet één vaste
  combinatie met zichzelf.
- **Stop en fill-regel worden opnieuw uitgevochten** op de gepermuteerde bars. De bar ná een
  marubozu is in de nepwereld een andere bar, dus de fill lukt wel of niet en de stop wordt wel
  of niet geraakt.

### 6.4 Hoe het aantal trades aan de statistiek vastzit

De maatstaf wordt berekend over de **hele rendementenreeks** van de periode, niet per trade.
20 trades of 500 trades geven allebei één profit factor. Maar het aantal trades werkt op twee
manieren door:

1. **Er moet een ondergrens zijn.** Zonder minimum vindt de optimizer een combinatie met 3
   trades en PF 8,0. Elke combinatie onder bijvoorbeeld 30 trades krijgt score `−inf` en valt
   af. Die drempel ligt vóór het kijken vast.

2. **De rest regelt de permutatietoets vanzelf.** Handelt je strategie maar 12 keer, dan
   handelen de gepermuteerde versies óók ~12 keer, en hún profit factors zijn net zo ruizig.
   De nulverdeling wordt daardoor breed en je hebt een véél betere echte PF nodig voor een lage
   p-waarde. **Weinig trades = zwak bewijs, en de toets weet dat uit zichzelf.** Een aparte
   "is mijn steekproef groot genoeg"-toets is niet nodig.

### 6.5 Fill-regels: nooit een gratis optie

De regel "stap alleen in als mijn prijs binnen de range van de volgende dag valt" is een goede,
executeerbare regel en hoort in de strategie. Maar wees hier streng:

> **Een fill-regel mag je nooit een betere prijs geven dan de bar werkelijk bood.**

- **Buy-stop bóven de markt:** opent de volgende dag met een gap eroverheen, dan krijg je niet
  jouw prijs maar de open (slechter). In de probe: `entry = max(marubozu_close, open_volgende)`.
- **Limit ónder de markt:** gapt hij eronder, dan krijg je de open (beter geprijsd, maar je zit
  nu in een vallende markt).

Met dagbars kennen we de volgorde binnen de dag niet, dus nemen we consequent de ongunstige
lezing — ook wanneer één bar zowel stop als target raakt (dan telt de stop).

### 6.6 Wat de permutatietoets NIET kan zien: look-ahead

Een belangrijke ontdekking tijdens het bouwen. De voor de hand liggende positieve
controle — een strategie die stiekem naar het rendement van morgen kijkt — **werkt niet**:

> **Een permutatietoets kan look-ahead bias niet detecteren.**

Een valsspelende regel buit de nepwereld even goed uit als de echte (hij gluurt naar
wélke bar er nu naast ligt), scoort dus even hoog onder de nulhypothese, en komt uit op
p ≈ 0,5. De toets vraagt of de *volgorde* van de bars informatie bevat die
**achteruitkijkende** regels kunnen uitbuiten. Look-ahead moet je met code-review vangen,
niet met statistiek.

Daarom past `from_positions()` de verschuiving van één bar centraal toe, zodat geen enkele
strategie hem individueel fout kan doen.

### 6.7 Eerlijke waarschuwing: stops en volatiliteitsclustering

Permutatie vernietigt ook volatiliteitsclustering, en stops zijn daar gevoelig voor. In de
echte wereld komen grote bewegingen in trossen; in de nepwereld liggen ze gelijkmatig
verspreid. Een strategie met krappe stops ziet dus een andere stop-dynamiek in de nepwereld
dan in de echte, en het verschil dat de toets meet is dan deels dát — niet alleen
voorspelbaarheid.

Dit is een bekende beperking van de methode, geen fout in onze implementatie. **Mitigatie:** we
rapporteren aantal trades en stop-hit-rate op echte versus gepermuteerde data als diagnose.
Lopen die ver uiteen, dan is de vergelijking niet zuiver en moet de p-waarde met korrels zout.

---

## Bijlage — woordenlijst

| term | betekenis |
|---|---|
| **In-sample** | Het datadeel waarop je optimaliseert. Je kent het resultaat, dus het bewijst weinig. |
| **Out-of-sample (OOS)** | Data die de strategie nog nooit gezien heeft. Alleen hier tellen resultaten. |
| **Data-mining bias** | De opwaartse vertekening die ontstaat doordat je de beste uit veel varianten kiest. |
| **Permutatie** | Een herschikking van dezelfde gegevens. Hier: dezelfde dagbewegingen in een andere volgorde. |
| **Nulhypothese (H₀)** | De saaie verklaring die je probeert te verwerpen: "er zit geen exploiteerbare structuur in". |
| **p-waarde** | De kans om dit resultaat (of beter) te zien als H₀ waar is. Laag = onwaarschijnlijk toeval. |
| **MCPT** | Monte Carlo Permutation Test — de permutatietoets met een steekproef van permutaties in plaats van alle. |
| **Walk-forward** | Herhaald optimaliseren op een verschuivend venster en handelen op de periode erna. |
| **Drift** | De structurele opwaartse tendens van aandelen. Wordt makkelijk aangezien voor edge. |
| **Seriële afhankelijkheid** | Samenhang tussen opeenvolgende dagen — de bron van trends en mean reversion. |
| **Volatiliteitsclustering** | Wilde dagen volgen op wilde dagen, rustige op rustige. |
| **Survivorship bias** | Vertekening doordat verdwenen (failliete/overgenomen) aandelen ontbreken. |
| **Sharpe-ratio** | Rendement gedeeld door volatiliteit — rendement per eenheid risico. |
| **Profit factor** | Bruto winst gedeeld door bruto verlies. Boven 1 = winstgevend. |
| **Exchangeable (verwisselbaar)** | Eigenschap waarbij elke volgorde van de waarnemingen even waarschijnlijk is. |

---

## Deel 7 — Wat het gebouwde raamwerk opleverde (2026-08-07)

Het pakket staat in `stats_framework/`; de technische documentatie is
`stats_framework/stats_framework.md`. Twee ontwerpbeslissingen uit Deel 5 moesten worden
bijgesteld zodra het ding draaide — beide om een leerzame reden.

### 7.1 Correctie: profit factor is blind voor sizing

PF is **schaal-invariant**: vermenigvuldig alle rendementen met een factor en PF verandert
niet. Volatiliteitsschaling vermenigvuldigt met een *tijdsvariërende* factor, en PF beweegt
nauwelijks mee. Op de volscale-controle koos de optimizer daardoor de **minst** geschaalde
variant (exposure 0,99 — gewoon buy-and-hold) en kwam p uit op 0,60.

De maatstaf is nu **per strategie** ingesteld: `pf` voor strategieën met discrete trades
(elke trade is winst of verlies), `sharpe` voor continue exposure. Dat mag, juist omdat
scores nooit tussen strategieën vergeleken worden — alleen met de eigen permutaties.

### 7.2 Correctie: permutatie ziet geen look-ahead

Zie §6.6. De positieve controle werd daarom **volatiliteitsschaling** in plaats van een
orakel-strategie.

### 7.3 Detectiekracht — het belangrijkste getal

Op synthetische data met geïnjecteerde trend van bekende sterkte (gemeten bij de bouw
op 2026-08-07; regime-wisselende drift, gemiddelde duur 60 bars, dagvolatiliteit 1,1%):

| sterkte | echte Sharpe | null-gemiddelde | p | seeds significant |
|---|---|---|---|---|
| 0,00 | 0,242 | 0,291 | 0,426 | 0/3 |
| 0,05 | 0,366 | 0,354 | 0,356 | 0/3 |
| 0,10 | 0,630 | 0,442 | 0,099 | 1/3 |
| 0,20 | 1,657 | 0,682 | **0,010** | **3/3** |
| 0,40 | 3,250 | 1,210 | **0,010** | **3/3** |

**De machinerie klopt in beide richtingen:** bij sterkte 0 vindt hij correct níets, en vanaf
sterkte 0,20 detecteert hij betrouwbaar. De drempel ligt rond 0,15-0,20, wat op deze
steekproefgrootte neerkomt op een in-sample Sharpe van ongeveer 1,5.

Dat is een hoge lat, en het is het nuttigste getal uit deze hele exercitie: **op één
instrument over acht jaar met een bescheiden rooster zijn subtiele effecten simpelweg niet
te bewijzen.** Meer data (een panel) is de knop om daaraan te draaien.

### 7.4 De drie echte runs

| strategie | rol | statistiek | null-gem. | p | uitkomst |
|---|---|---|---|---|---|
| `volscale` | positieve controle | Sharpe 0,911 | 0,897 | 0,348 | zakt |
| `marubozu` | negatieve controle | PF 4,122 | 2,610 | 0,080 | zakt (correct) |
| `trend` | echte kandidaat | Sharpe 0,702 | 0,718 | 0,527 | zakt |

**`marubozu` is de leerzaamste regel.** De in-sample profit factor is **4,12** — een getal
dat eruitziet als een afgewerkt product. De toets laat zien dat een zoektocht over 36
combinaties op pure ruis routineus PF 2,61 oplevert, en dat 4,12 in 8% van de gevallen door
toeval ontstaat. We wéten uit de diepgaande studie dat dit patroon geen edge heeft — het
raamwerk beoordeelde dus correct een resultaat dat anders zeer verleidelijk was geweest.

**`volscale` zakte, en dat is een echt resultaat, geen bug.** Vol-scaling tilt Sharpe wel
degelijk van 0,777 (buy-and-hold) naar 0,911. Maar de selectie over 16 combinaties alléén
tilt de *gepermuteerde* nulverdeling al naar 0,897 — vrijwel de hele schijnbare verbetering
is zoekbias. Het effect is echt en te klein om op deze steekproef te bewijzen.

**`trend` scoorde ónder zijn eigen nulverdeling** (0,702 tegen 0,718), consistent met de
benchmarkstudie van 2026-07 waar de 200d-filter zowel op rendement als op
rendement/drawdown onderdeed voor buy-and-hold.

### 7.5 De trade-count diagnose

Stap 2 rapporteert het aantal trades echt versus gepermuteerd, omdat permutatie ook
volatiliteitsclustering vernietigt (§6.7). Grote afwijking = de twee werelden zijn niet
zuiver vergelijkbaar:

- `marubozu` 39 tegen 50 — mild
- `trend` 72 tegen 37 — **groot**; echte data kruist een voortschrijdend gemiddelde veel
  vaker dan gepermuteerde data, dus die p-waarde verdient extra scepsis

### 7.6 Conclusie van de ijking

Het raamwerk is bruikbaar en eerlijk: het vindt niets waar niets is, en het vindt wél iets
zodra het er duidelijk genoeg in zit. De prijs is dat we nu wéten hoe hoog de lat ligt —
en dat de lat hoog is. Dat is geen tegenvaller maar precies de informatie die we misten bij
VCP, momentum en het Marubozu-patroon.

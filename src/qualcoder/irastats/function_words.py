# -*- coding: utf-8 -*-

"""
This file is part of QualCoder.

QualCoder is free software: you can redistribute it and/or modify it under the
terms of the GNU Lesser General Public License as published by the Free Software
Foundation, either version 3 of the License, or (at your option) any later version.

QualCoder is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.
See the GNU General Public License for more details.

You should have received a copy of the GNU Lesser General Public License along with QualCoder.
If not, see <https://www.gnu.org/licenses/>.

Authors: Colin Curtain C, Kai Droege, Justin Missaghieh--Poncet, Lorenzo Salomón
https://github.com/ccbogel/QualCoder
https://qualcoder.wordpress.com/
https://qualcoder.org/
"""

"""Function words for lexicometry: closed word classes only.

IRaMuTeQ makes articles, determiners, pronouns, prepositions, conjunctions,
auxiliary verbs and adverbs of negation or degree supplementary forms, and keeps
nouns, verbs, adjectives and the other adverbs active. These lists follow that
rule. They are written for this module and deliberately leave out content words
(work, time, country...), which the general stopword lists of
qualcoder.stopwords also remove.
"""

from typing import Iterable, Optional

from .text import load_stopwords

_ES = """
el la los las lo un una uno unos unas al del
este esta estos estas esto ese esa esos esas eso aquel aquella aquellos aquellas aquello
éste ésta éstos éstas ése ésa ésos ésas aquél aquélla aquéllos aquéllas
mi mis tu tus su sus nuestro nuestra nuestros nuestras vuestro vuestra vuestros vuestras
mío mía míos mías tuyo tuya tuyos tuyas suyo suya suyos suyas
yo tú vos él ella ello nosotros nosotras vosotros vosotras ellos ellas usted ustedes
me te se nos os le les mí ti conmigo contigo consigo algo alguien nada nadie
que qué quien quién quienes quiénes cual cuál cuales cuáles cuyo cuya cuyos cuyas
donde dónde adonde cuando cuándo como cómo cuanto cuánto cuanta cuánta cuantos cuántos cuantas cuántas
algún alguno alguna algunos algunas ningún ninguno ninguna ningunos ningunas
otro otra otros otras mismo misma mismos mismas tanto tanta tantos tantas
todo toda todos todas cada varios varias demás cualquier cualquiera cualesquiera ambos ambas sendos sendas
mucho mucha muchos muchas poco poca pocos pocas bastante bastantes demasiado demasiada demasiados demasiadas
a ante bajo con contra de desde durante en entre excepto hacia hasta mediante para pa por según sin sobre tras
y e ni o u pero sino aunque porque pues si mientras conque
haber he has ha hemos habéis han hay había habías habíamos habíais habían hube hubiste hubo hubimos
hubisteis hubieron habré habrás habrá habremos habréis habrán habría habrías habríamos habríais habrían
haya hayas hayamos hayáis hayan hubiera hubieras hubiéramos hubierais hubieran hubiese hubieses
hubiésemos hubieseis hubiesen habiendo habido
ser soy eres es somos sois son era eras éramos erais eran fui fuiste fue fuimos fuisteis fueron
seré serás será seremos seréis serán sería serías seríamos seríais serían sea seas seamos seáis sean
fueras fuéramos fuerais fueran fuese fueses fuésemos fueseis fuesen siendo sido
estar estoy estás está estamos estáis están estaba estabas estábamos estabais estaban estuve estuviste
estuvo estuvimos estuvisteis estuvieron estaré estarás estará estaremos estaréis estarán estaría
estarías estaríamos estaríais estarían esté estés estemos estéis estén estuviera estuvieras
estuviéramos estuvierais estuvieran estuviese estuviesen estando
no sí ya más menos muy tan también tampoco
"""

_FR = """
le la les l un une des du de d au aux
ce cet cette ces ça cela ceci celui celle ceux celles celui-ci celle-ci ceux-ci celles-ci
celui-là celle-là ceux-là celles-là uns
mon ma mes ton ta tes son sa ses notre nos votre vos leur leurs
je j tu il elle on nous vous ils elles me m te t se s lui y en moi toi soi eux
qui que qu quoi dont où lequel laquelle lesquels lesquelles auquel auxquels auxquelles duquel desquels
desquelles quel quelle quels quelles
à après avant avec chez contre dans depuis derrière dès devant durant entre envers hors jusque jusqu
malgré par parmi pendant pour sans sauf selon sous sur vers via
et ou ni mais donc car puis voire est-à-dire quand si comme lorsque lorsqu puisque puisqu quoique quoiqu
tout toute tous toutes chaque aucun aucune nul nulle autre autres même mêmes plusieurs
certain certaine certains certaines quelque quelques quelqu'un quelqu'une chacun chacune quiconque rien
être suis es est sommes êtes sont étais était étions étiez étaient fus fut fûmes fûtes furent
serai seras sera serons serez seront serais serait serions seriez seraient sois soit soyons soyez soient
fusse fût été étant
avoir ai as a avons avez ont avais avait avions aviez avaient eus eut eûmes eûtes eurent aurai auras
aura aurons aurez auront aurais aurait aurions auriez auraient aie aies ait ayons ayez aient eusse eût
eu ayant
ne n non oui pas plus moins très si aussi beaucoup peu trop assez
"""

_EN = """
the a an this that these those my your his her its our their mine yours hers ours theirs
i me you he him she it we us they them myself yourself himself herself itself ourselves yourselves themselves
who whom whose which what where when why how there whoever whatever whichever
someone somebody something anyone anybody anything everyone everybody everything nobody none nothing
of in on at by for with about against between into through during before after above below to from
up down out off over under than among within without upon onto along across behind toward towards
throughout despite except besides via per
and or nor but so yet if because as while although though since unless until whether
all any both each every some such other others another same either neither several many much few enough
be am is are was were been being have has had having do does did doing
will would shall should can could may might must
i'm i've i'd i'll you're you've you'd you'll he's she's it's we're we've we'd we'll they're they've
they'd they'll that's there's isn't aren't wasn't weren't hasn't haven't hadn't doesn't don't didn't
won't wouldn't shan't shouldn't can't cannot couldn't mustn't
not no yes too also very more most less
"""

_PT = """
o a os as um uma uns umas ao à aos às do da dos das no na nos nas num numa nuns numas dum duma pelo pela pelos pelas
este esta estes estas isto esse essa esses essas isso aquele aquela aqueles aquelas aquilo
deste desta destes destas disto desse dessa desses dessas disso daquele daquela daqueles daquelas daquilo
neste nesta nestes nestas nisto nesse nessa nesses nessas nisso naquele naquela naqueles naquelas naquilo
àquele àquela àqueles àquelas àquilo dele dela deles delas nele nela neles nelas
doutro doutra doutros doutras noutro noutra noutros noutras nalgum nalguma nalguns nalgumas
meu minha meus minhas teu tua teus tuas seu sua seus suas nosso nossa nossos nossas vosso vossa vossos vossas
eu tu ele ela nós vós eles elas você vocês me te se lhe lhes mim ti si comigo contigo consigo conosco connosco
algo alguém nada ninguém tudo
que quem qual quais cujo cuja cujos cujas onde quando como quanto quanta quantos quantas
ante após até com contra de desde durante em entre exceto mediante para perante por sem sob sobre trás
pra pras pro pros
e nem ou mas porém contudo todavia portanto porque pois se embora enquanto
muita muitos muitas pouco pouca poucos poucas bastante bastantes demais ambos ambas qualquer quaisquer tal tais
todo toda todos todas cada algum alguma alguns algumas nenhum nenhuma outro outra outros outras
mesmo mesma mesmos mesmas tanto tanta tantos tantas vários várias
ser sou és é somos sois são era eras éramos éreis eram fui foste foi fomos fostes foram serei serás será
seremos sereis serão seria serias seríamos seríeis seriam seja sejas sejamos sejais sejam fosse fosses
fôssemos fôsseis fossem for fores formos fordes forem sendo sido
estar estou estás está estamos estais estão estava estavas estávamos estáveis estavam estive estiveste
esteve estivemos estivestes estiveram estarei estarás estará estaremos estareis estarão estaria estariam
esteja estejas estejamos estejam estivesse estivessem estiver estiverem estando
haver há havia haviam houve haverá haveria haja hajam houvesse houver havendo havido
ter tenho tens tem temos têm tinha tinhas tínhamos tinham tive teve tivemos tiveram terei terá teremos terão
teria teriam tenha tenhamos tenham tivesse tivessem tiver tiverem tendo tido
não sim já mais menos muito tão também
"""

_IT = """
il lo la i gli le un uno una l al allo alla ai agli alle del dello della dei degli delle dal dallo dalla
dai dagli dalle nel nello nella nei negli nelle sul sullo sulla sui sugli sulle col coi
questo questa questi queste quello quella quelli quelle quel quei quegli ciò
mio mia miei mie tuo tua tuoi tue suo sua suoi sue nostro nostra nostri nostre vostro vostra vostri vostre loro
io tu lui lei egli ella esso essa noi voi essi esse mi ti si ci vi li ne me te sé
qualcosa qualcuno qualcuna chiunque ognuno ognuna niente nulla coloro colui colei altrui
che chi cui quale quali qual dove quando come quanto quanta quanti quante
a ad da di in con su per tra fra senza sopra sotto verso dopo prima contro
durante mediante tramite entro attraverso presso nonostante secondo
e ed o od né ma però perché poiché se anche mentre sebbene benché
oppure ovvero ossia nonché finché affinché purché qualora
tutto tutta tutti tutte ogni ciascun ciascuno ciascuna alcun alcuno alcuna alcuni alcune nessun nessuno nessuna
qualche qualsiasi qualunque tale tali molta molti molte poco poca pochi poche troppo troppa troppi troppe
entrambi entrambe
altro altra altri altre stesso stessa stessi stesse tanto tanta tanti tante
essere esser stata sono sei è siamo siete ero eri era eravamo eravate erano fui fosti fu fummo foste furono
sarò sarai sarà saremo sarete saranno sarei saresti sarebbe saremmo sareste sarebbero sia siano
fossi fosse fossimo fossero essendo
avere aver ho hai ha abbiamo avete hanno avevo avevi aveva avevamo avevate avevano ebbi avesti ebbe avemmo
aveste ebbero avrò avrai avrà avremo avrete avranno avrei avresti avrebbe avremmo avreste avrebbero
abbia abbiate abbiano avessi avesse avessimo avessero avendo avuto
non no sì già più meno molto così
"""

_DE = """
der die das den dem des ein eine einen einem einer eines kein keine keinen keinem keiner keines
dieser diese dieses diesen diesem dies jener jene jenes jenen jenem
solcher solche solches solchen solchem derselbe dieselbe dasselbe denselben derselben selben selbst selber
mein meine meinen meinem meiner meines dein deine deinen deinem deiner deines sein seine seinen seinem
seiner seines ihr ihre ihren ihrem ihrer ihres unser unsere unseren unserem unserer euer eure euren eurem
ich du er sie es wir mich dich sich uns euch mir dir ihm ihn ihnen man
etwas nichts jemand jemanden jemandem niemand niemanden niemandem
wer wen wem wessen was welcher welche welches welchen welchem wo wann wie warum dessen deren denen
ab an auf aus außer bei bis durch für gegen gegenüber hinter in innerhalb außerhalb mit nach neben ohne pro
seit statt trotz über um unter von vor während wegen aufgrund zu zum zur zwischen
im am ins ans vom beim ums aufs fürs übers
und oder aber denn sondern doch dass daß ob weil wenn als obwohl damit da bevor nachdem indem sodass falls
sofern sowie sowohl weder entweder
alle alles aller allen allem jeder jede jedes jeden jedem mancher manche manches einige einiger einigen
andere anderen anderer anderes anderem viel viele vielen vieler wenig wenige wenigen mehrere mehreren mehrerer
beide beiden beider meisten
sein bin bist ist sind seid war warst waren wart gewesen wäre wären sei seien
haben habe hast hat habt hatte hattest hatten hattet gehabt hätte hätten
werden werde wirst wird werdet wurde wurdest wurden wurdet geworden worden würde würden
können kann kannst könnt konnte konnten könnte könnten müssen muss muß musst müsst musste mussten müsste müssten
sollen soll sollst sollte sollten wollen will willst wollte wollten dürfen darf darfst durfte durften dürfte dürften
mögen mag möchte möchten
nicht nein ja schon mehr sehr auch nur
"""

# pieces left when text.tokenize splits elisions at the apostrophe (l'homme -> l, homme; don't -> do, t)
_ELISIONS = {
    "fr": "l d j n s c m t qu jusqu lorsqu puisqu quoiqu",
    "en": "s t d ll re ve m don doesn didn isn aren wasn weren hasn haven hadn couldn wouldn shouldn mustn ain",
    "pt": "d",
    "it": "l d c m n t v s un dell all dall nell sull coll quest quell dov com cos anch",
    "de": "s",
}

FUNCTION_WORDS = {
    "es": frozenset(_ES.split()),
    "fr": frozenset(_FR.split()) | frozenset(_ELISIONS["fr"].split()),
    "en": frozenset(_EN.split()) | frozenset(_ELISIONS["en"].split()),
    "pt": frozenset(_PT.split()) | frozenset(_ELISIONS["pt"].split()),
    "it": frozenset(_IT.split()) | frozenset(_ELISIONS["it"].split()),
    "de": frozenset(_DE.split()) | frozenset(_ELISIONS["de"].split()),
}


def load_function_words(language: str = "fr", extra_words: Optional[Iterable[str]] = None,
                        custom_path: Optional[str] = None) -> set:
    """Function words of a language, plus extra words and an optional editable
    file (see load_stopwords). Languages without a list of their own use the
    general stopword list. """

    if language not in FUNCTION_WORDS:
        return load_stopwords(language, extra_words=extra_words, custom_path=custom_path)
    return set(FUNCTION_WORDS[language]) | load_stopwords("", extra_words=extra_words, custom_path=custom_path)

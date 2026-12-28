"""Conservative Greek source-to-dictionary lemma compatibility rules.

The lexicon stores three identities separately:

* ``source_lemma``: the raw lemma from MorphGNT or OSHB.
* ``lemma`` / ``normalized_lemma`` / ``normalized_lemma_exact``: the searchable
  display identity.
* ``dictionary_lemma``: the lemma of the resolved Strong's dictionary entry.

MACULA Greek supplies a Strong's number for each token.  Assigning that entry
requires both a surface match and a source-supported lemma relationship.  A
reference and word position alone are not enough.  Relationships that are
documented Strong's numbering conventions or legitimate inflections are
accepted with a named classification.  Incorrect lexical assignments are
rejected explicitly and reported as ``source_gap`` tokens.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable
from xml.etree import ElementTree as ET

from framework.canonical_library.lexicon_normalization import (
    normalize_lemma_identity,
    normalize_script_form,
)

ACCEPTED_CATEGORIES = frozenset(
    {
        "exact",
        "normalized_script",
        "dictionary_inflection",
        "pronoun_paradigm",
        "dictionary_headword_variant",
        "orthographic_variant",
        "proper_name_variant",
        "prefixed_variant",
        "particle_compound",
        "multiword_strongs_headword",
        "derivational_variant",
        "inflection_degree",
        "compound_headword",
        "cross_source_reflexive_autos",
        "cross_source_lemma_convention",
        "inflection_paradigm",
        "source_entry_exact_macula_lemma_annotation_error",
    }
)


@dataclass(frozen=True)
class LemmaCompatibility:
    classification: str
    accepted: bool
    evidence: str = ""


# Documented conventions and reviewed acceptances.  Explicit decisions take
# precedence over heuristic stem rules.
ACCEPTED_OVERRIDES: dict[tuple[str, str], tuple[str, str]] = {
    ("αὐτός", "G848"): (
        "cross_source_reflexive_autos",
        "Strong's G848 αὑτοῦ is an alternate spelling of ἑαυτοῦ (see G1438); "
        "MACULA assigns the reflexive G848 to these αὐτός forms, while MorphGNT "
        "lemmatizes them as αὐτός. Accepted as an explicit cross-source convention.",
    ),
    ("οἶδα", "G1492"): (
        "dictionary_headword_variant",
        "Strong's G1492 uses the present stem εἴδω; οἶδα is the perfect form of "
        "the same verb and the dictionary definition explicitly describes the "
        "past/perfect usage.",
    ),
    ("οἶδα", "G2467"): (
        "dictionary_headword_variant",
        "Strong's G2467 ἴσημι is a variant/alternate form of οἶδα; the dictionary "
        "entry gives 'to know' and refers to G1492.",
    ),
    ("πίμπλημι", "G4130"): (
        "dictionary_headword_variant",
        "Strong's G4130 head πλήθω and πίμπλημι are variant forms of the same verb.",
    ),
    ("μιμνῄσκομαι", "G3415"): (
        "dictionary_headword_variant",
        "Strong's G3415 μνάομαι and μιμνήσκομαι are alternate forms of the same verb.",
    ),
    ("συνίστημι", "G4921"): (
        "dictionary_headword_variant",
        "Strong's G4921 συνιστάω and συνίστημι are variant forms of the same verb.",
    ),
    ("ὀψία", "G3798"): (
        "dictionary_headword_variant",
        "Strong's G3798 ὄψιος and ὀψία are masculine/feminine forms of the same adjective/noun.",
    ),
    ("διαρρήγνυμι", "G1284"): (
        "dictionary_headword_variant",
        "Strong's G1284 διαρήσσω and διαρρήγνυμι are variant forms of the same verb.",
    ),
    ("ἀνεκτός", "G414"): (
        "inflection_degree",
        "Strong's G414 cites the comparative head ἀνεκτότερος for positive ἀνεκτός.",
    ),
    ("ἔπειμι", "G1966"): (
        "dictionary_inflection",
        "Strong's G1966 head ἐπιοῦσα is the feminine participle of ἔπειμι.",
    ),
    ("ἐνενήκοντα", "G1768"): (
        "dictionary_headword_variant",
        "Strong's G1768 is the compound numeral ἐννενηκονταεννέα ('ninety-nine', "
        "KJV 'ninety and nine'); ἐνενήκοντα is its 'ninety' component in this phrase.",
    ),
    ("Ἄλφα", "G1"): (
        "orthographic_variant",
        "Strong's G1 names the letter Α (alpha); Ἄλφα is the spelled-out form.",
    ),
    ("εἵνεκεν", "G1752"): (
        "orthographic_variant",
        "Strong's G1752 ἕνεκα and εἵνεκεν are movable/orthographic forms of the same word.",
    ),
    ("σύμφορον", "G4851"): (
        "dictionary_inflection",
        "Strong's G4851 συμφέρω has neuter form σύμφορον.",
    ),
    ("ψίξ", "G5589"): (
        "dictionary_headword_variant",
        "Strong's G5589 head ψιχίον; MorphGNT/MACULA use the related form ψίξ/ψιχίων.",
    ),
    ("ἀντιλέγω", "G471"): (
        "dictionary_inflection",
        "Strong's G471 ἀντέπω is the suppletive aorist form of ἀντιλέγω.",
    ),
    ("συνοράω", "G4894"): (
        "dictionary_inflection",
        "Strong's G4894 συνείδω is the aorist/perfect stem corresponding to present συνοράω.",
    ),
    ("ἄχρις", "G891"): (
        "orthographic_variant",
        "Strong's G891 ἄχρι and ἄχρις are movable-sigma variants.",
    ),
    ("ἐφοράω", "G1896"): (
        "dictionary_inflection",
        "Strong's G1896 ἐπεῖδον is the aorist stem of ἐφοράω.",
    ),
    ("ἔνθεν", "G1782"): (
        "dictionary_headword_variant",
        "Strong's G1782 ἐντεῦθεν and ἔνθεν are variant adverbs of the same root.",
    ),
    ("ἥσσων", "G2276"): (
        "orthographic_variant",
        "Strong's G2276 ἥττον and ἥσσων are Attic/koine orthographic variants.",
    ),
    ("Νέα", "G3496"): (
        "compound_headword",
        "Strong's G3496 Νεάπολις is a compound place name beginning with Νέα.",
    ),
    ("δεισιδαίμων", "G1174"): (
        "inflection_degree",
        "Strong's G1174 cites comparative δεισιδαιμονέστερος for δεισιδαίμων.",
    ),
    ("διαπαρατριβή", "G3859"): (
        "orthographic_variant",
        "Strong's G3859 παραδιατριβή and διαπαρατριβή are manuscript/orthographic variants.",
    ),
    ("εὐπάρεδρον", "G2145"): (
        "orthographic_variant",
        "Strong's G2145 εὐπρόσεδρος and εὐπάρεδρον are orthographic variants of the same adjective.",
    ),
    ("θά", "G3134"): (
        "multiword_strongs_headword",
        "Strong's G3134 is the multiword headword μαρὰν ἀθά; θά is its second component.",
    ),
    ("μαράνα", "G3134"): (
        "multiword_strongs_headword",
        "Strong's G3134 is the multiword headword μαρὰν ἀθά; μαράνα is its first component.",
    ),
    ("θορυβάζω", "G5182"): (
        "orthographic_variant",
        "Strong's G5182 τυρβάζω and θορυβάζω are orthographic variants of the same verb.",
    ),
    ("κίχρημι", "G5531"): (
        "dictionary_headword_variant",
        "Strong's G5531 χράω and κίχρημι are variant forms of the same verb.",
    ),
    ("κατήγωρ", "G2725"): (
        "orthographic_variant",
        "Strong's G2725 κατήγορος and κατήγωρ are variant forms of the same noun.",
    ),
    ("καταβαρύνομαι", "G925"): (
        "prefixed_variant",
        "Strong's G925 βαρύνω with prefixed κατα- (middle voice καταβαρύνομαι).",
    ),
    ("κατευλογέω", "G2127"): (
        "prefixed_variant",
        "Strong's G2127 εὐλογέω with prefixed κατα- (κατευλογέω).",
    ),
    ("κατωτέρω", "G2736"): (
        "inflection_degree",
        "Strong's G2736 κάτω with comparative suffix -τέρω (κατωτέρω).",
    ),
    ("κλινάριον", "G2825"): (
        "dictionary_headword_variant",
        "Strong's G2825 κλίνη; κλινάριον is its diminutive form.",
    ),
    ("παρακαθέζομαι", "G3869"): (
        "dictionary_headword_variant",
        "Strong's G3869 παρακαθίζω and παρακαθέζομαι are active/middle forms of the same verb.",
    ),
    ("πλατεῖα", "G4116"): (
        "dictionary_inflection",
        "Strong's G4116 πλατύς; πλατεῖα is its feminine/substantival form.",
    ),
    ("σπουδαίως", "G4708"): (
        "inflection_degree",
        "Strong's G4708 cites comparative σπουδαιοτέρως for σπουδαίως.",
    ),
    ("συμμορφίζομαι", "G4833"): (
        "dictionary_headword_variant",
        "Strong's G4833 συμμορφόω and συμμορφίζομαι are variant forms of the same verb.",
    ),
    ("συμπίπτω", "G4098"): (
        "prefixed_variant",
        "Strong's G4098 πίπτω with prefixed συν- (συμπίπτω).",
    ),
    ("τυπικῶς", "G5179"): (
        "derivational_variant",
        "Strong's G5179 τύπος with adverbial suffix -ικῶς (τυπικῶς).",
    ),
    ("ἀκριβής", "G196"): (
        "inflection_degree",
        "Strong's G196 cites superlative ἀκριβέστατος for ἀκριβής.",
    ),
    ("ἀλλαχοῦ", "G237"): (
        "dictionary_headword_variant",
        "Strong's G237 ἀλλαχόθεν and ἀλλαχοῦ are variant adverbs of the same root.",
    ),
    ("ἀφθορία", "G90"): (
        "orthographic_variant",
        "Strong's G90 ἀδιαφθορία and SBLGNT/MorphGNT ἀφθορία are textual/orthographic variants.",
    ),
    ("ἄγγος", "G30"): (
        "dictionary_headword_variant",
        "Strong's G30 ἀγγεῖον and ἄγγος are variant forms of the same noun.",
    ),
    ("ἅλα", "G251"): (
        "dictionary_inflection",
        "Strong's G251 ἅλς; ἅλα is its accusative form.",
    ),
    ("ἐμπίμπρημι", "G1714"): (
        "dictionary_headword_variant",
        "Strong's G1714 ἐμπρήθω and ἐμπίμπρημι are variant forms of the same verb.",
    ),
    ("ἐπάρατος", "G1944"): (
        "dictionary_headword_variant",
        "Strong's G1944 ἐπικατάρατος and ἐπάρατος are variant forms of the same adjective.",
    ),
    ("ὑπερεκχύννομαι", "G5240"): (
        "dictionary_headword_variant",
        "Strong's G5240 ὑπερεκχύνω and middle ὑπερεκχύννομαι are voice forms of the same verb.",
    ),
    ("ἀπογίνομαι", "G581"): (
        "dictionary_inflection",
        "Strong's G581 head ἀπογενόμενος is the aorist participle of ἀπογίνομαι.",
    ),
    ("ὑπεροράω", "G5237"): (
        "dictionary_inflection",
        "Strong's G5237 ὑπερείδω/ὑπεριδών is the aorist form of ὑπεροράω.",
    ),
    ("δέω", "G1163"): (
        "dictionary_inflection",
        "Strong's G1163 δεῖ is the impersonal form lemmatized under δέω in MorphGNT.",
    ),
    ("λέγω", "G4483"): (
        "cross_source_lemma_convention",
        "Strong's G4483 ῥέω/ἐρρήθη is the Strong's number for ἐρρέθη; MorphGNT "
        "lemmatizes ἐρρέθη under λέγω while MACULA uses ῥέω.",
    ),
    ("ἐλαία", "G1638"): (
        "cross_source_lemma_convention",
        "Strong's G1638 Ἐλαιών is the Mount of Olives; MorphGNT uses ἐλαία for "
        "the same place name, while MACULA uses Ἐλαιῶν.",
    ),
    ("θαρσέω", "G2292"): (
        "orthographic_variant",
        "Strong's G2292 θαρσέω/θαρρέω are orthographic variants of the same verb.",
    ),
    ("ἄγω", "G33"): (
        "dictionary_inflection",
        "MACULA lemma ἄγε is the imperative form of Strong's G33 ἄγω.",
    ),
    ("συναπάγω", "G4879"): (
        "dictionary_inflection",
        "MACULA lemma συναπάγομαι is the middle form of Strong's G4879 συναπάγω.",
    ),
    ("στοιχεῖον", "G4747"): (
        "dictionary_inflection",
        "MACULA lemma στοιχεῖα is the plural form of Strong's G4747 στοιχεῖον.",
    ),
    ("Νύμφα", "G3564"): (
        "dictionary_inflection",
        "MACULA lemma Νύμφας is an inflected form of the personal name Νύμφα.",
    ),
    ("ἱερός", "G2411"): (
        "dictionary_inflection",
        "Strong's G2411 ἱερόν is the temple noun related to source lemma ἱερός.",
    ),
    ("λέγω", "G2036"): (
        "dictionary_headword_variant",
        "Strong's G2036 ἔπω/εἶπον is the suppletive aorist stem of λέγω.",
    ),
    ("λέγω", "G2046"): (
        "dictionary_headword_variant",
        "Strong's G2046 ἐρέω is the suppletive future stem of λέγω.",
    ),
    ("ὁράω", "G1492"): (
        "dictionary_headword_variant",
        "Strong's G1492 εἴδω is used in past tenses corresponding to present ὁράω.",
    ),
    ("ἐσθίω", "G5315"): (
        "dictionary_headword_variant",
        "Strong's G5315 φάγω is the suppletive aorist stem of ἐσθίω.",
    ),
    ("μέγας", "G3187"): (
        "inflection_degree",
        "Strong's G3187 μείζων is the comparative of μέγας.",
    ),
    ("πολύς", "G4119"): (
        "inflection_degree",
        "Strong's G4119 πλείων is the comparative of πολύς.",
    ),
    ("πολύς", "G4118"): (
        "inflection_degree",
        "Strong's G4118 πλεῖστος is the superlative of πολύς.",
    ),
    ("εἷς", "G3391"): (
        "dictionary_inflection",
        "Strong's G3391 μία is the feminine form of εἷς.",
    ),
    ("ἕνεκεν", "G1752"): (
        "orthographic_variant",
        "Strong's G1752 ἕνεκα and ἕνεκεν are movable-ending variants.",
    ),
    ("οἶμαι", "G3633"): (
        "orthographic_variant",
        "Strong's G3633 οἴομαι and οἶμαι are contracted/orthographic variants.",
    ),
    ("πλοῦς", "G4144"): (
        "orthographic_variant",
        "Strong's G4144 πλόος and contracted πλοῦς are orthographic variants.",
    ),
    ("νοέω", "G3539"): (
        "orthographic_variant",
        "Strong's G3539 νοιέω and νοέω are orthographic variants.",
    ),
    ("ἕλκω", "G1670"): (
        "dictionary_headword_variant",
        "Strong's G1670 ἑλκύω and ἕλκω are variant forms of the same verb.",
    ),
    ("γαμίζω", "G1061"): (
        "dictionary_headword_variant",
        "Strong's G1061 γαμίσκω and γαμίζω are variant forms of the same verb.",
    ),
    ("ἐγκακέω", "G1573"): (
        "orthographic_variant",
        "Strong's G1573 ἐκκακέω/ἐγκακέω are orthographic variants.",
    ),
    ("ἐραυνάω", "G2045"): (
        "orthographic_variant",
        "Strong's G2045 ἐρευνάω/ἐραυνάω are orthographic variants.",
    ),
    ("ἐξεραυνάω", "G1830"): (
        "orthographic_variant",
        "Strong's G1830 ἐξερευνάω/ἐξεραυνάω are orthographic variants.",
    ),
    ("ἄρσην", "G730"): (
        "orthographic_variant",
        "Strong's G730 ἄρσην/ἄῤῥην are orthographic variants.",
    ),
    ("λεγιών", "G3003"): (
        "orthographic_variant",
        "Strong's G3003 λεγεών/λεγιών are orthographic variants.",
    ),
    ("προσωπολημψία", "G4382"): (
        "orthographic_variant",
        "Strong's G4382 προσωποληψία/προσωπολημψία are orthographic variants.",
    ),
    ("ἐμπίμπλημι", "G1705"): (
        "dictionary_headword_variant",
        "Strong's G1705 ἐμπίπλημι/ἐμπίμπλημι are variant forms of the same verb.",
    ),
    ("ἐσθής", "G2067"): (
        "dictionary_headword_variant",
        "Strong's G2067 entry and source lemma ἐσθής/ἔσθησις are related noun forms.",
    ),
    ("ὀρθρινός", "G3721"): (
        "dictionary_headword_variant",
        "Strong's G3721 ὄρθριος/ὀρθρινός are variant adjectives.",
    ),
    ("Μωϋσῆς", "G3475"): (
        "proper_name_variant",
        "Strong's G3475 Μωσεύς and source Μωϋσῆς are spelling variants of the same name.",
    ),
    ("Δαυίδ", "G1138"): (
        "proper_name_variant",
        "Strong's G1138 Δαβίδ and source Δαυίδ are spelling variants of the same name.",
    ),
    ("Καφαρναούμ", "G2584"): (
        "proper_name_variant",
        "Strong's G2584 Καπερναούμ and source Καφαρναούμ are spelling variants of the same place name.",
    ),
    ("Μαθθαῖος", "G3156"): (
        "proper_name_variant",
        "Strong's G3156 Ματθαῖος and source Μαθθαῖος are spelling variants of the same name.",
    ),
    ("Ἰωβήλ", "G5601"): (
        "proper_name_variant",
        "SBLGNT Ἰωβήλ is a textual name variant in the genealogy; kept explicitly classified.",
    ),
    ("Ῥαιφάν", "G4481"): (
        "proper_name_variant",
        "Strong's G4481 Ῥεμφάν and SBLGNT Ῥαιφάν are spelling variants of the same name.",
    ),
    ("ἐλεγμός", "G1650"): (
        "dictionary_headword_variant",
        "Strong's G1650 ἔλεγχος and source ἐλεγμός are variant noun forms.",
    ),
    ("ἐνάλιον", "G1724"): (
        "dictionary_inflection",
        "Strong's G1724 ἐνάλιος and neuter ἐνάλιον are inflectional forms.",
    ),
    ("ἑαυτοῦ", "G848"): (
        "dictionary_headword_variant",
        "Strong's G848 αὑτοῦ and ἑαυτοῦ are alternate forms of the reflexive pronoun.",
    ),
    ("ὅστις", "G3755"): (
        "dictionary_inflection",
        "Strong's G3755 ὅτου is an inflected form of the relative pronoun ὅστις.",
    ),
    ("εἴωθα", "G1486"): (
        "dictionary_headword_variant",
        "Strong's G1486 ἔθω and perfect εἴωθα are forms of the same verb.",
    ),
    ("κρείττων", "G2908"): (
        "inflection_degree",
        "Strong's G2908 κρεῖσσον and κρείττων are comparative spelling forms.",
    ),
    ("πονηρός", "G4191"): (
        "inflection_degree",
        "Strong's G4191 πονηρότερος is the comparative of πονηρός.",
    ),
    ("σπουδαῖος", "G4707"): (
        "inflection_degree",
        "Strong's G4707 σπουδαιότερος is the comparative of σπουδαῖος.",
    ),
    ("σύνοιδα", "G4894"): (
        "dictionary_headword_variant",
        "Strong's G4894 συνείδω and σύνοιδα are alternate present/perfect stems.",
    ),
    ("καλός", "G2568"): (
        "multiword_strongs_headword",
        "Strong's G2568 head is the place name Καλοὶ Λιμένες; καλός is a component.",
    ),
    ("ἀνάγαιον", "G508"): (
        "orthographic_variant",
        "Strong's G508 ἀνώγεον and source ἀνάγαιον are spelling variants of the same noun.",
    ),
    ("μέγας", "G3185"): (
        "inflection_degree",
        "Strong's G3185 μεῖζον is the comparative form of μέγας.",
    ),
}

# Incorrect or unverified lexical assignments.  These are never resolved to the
# named dictionary entry; tokens are kept as explicit ``source_gap`` rows.
REJECTED_OVERRIDES: dict[tuple[str, str], str] = {
    ("ἐν", "G1519"): "ἐν is G1722, not G1519 εἰς; MACULA strong attribute is incorrect.",
    ("ποιέω", "G4610"): "G4610 is Σιλουανός (Silvanus), unrelated to ποιέω.",
    ("πατήρ", "G3692"): "G3692 is ὀπή ('hole'), unrelated to πατήρ.",
    ("πᾶς", "G3596"): "G3596 is ὁδοιπορέω, unrelated to πᾶς.",
    ("περαιτέρω", "G4043"): "G4043 is περιπατέω, unrelated to περαιτέρω.",
    ("ἀπολύω", "G620"): "G620 is ἀπολείπω; ἀπολύω is G630.",
    ("καταβιβάζω", "G2597"): "G2597 is καταβαίνω; καταβιβάζω is a different verb.",
    ("ἔρχομαι", "G757"): "G757 is ἄρχω; ἔρχομαι is G2064.",
    ("προορίζω", "G4275"): "G4275 is προοράω/proείδω; προορίζω is G4309.",
    ("ἀνέχομαι", "G337"): "G337 is ἀναιρέω; ἀνέχομαι is a different verb.",
    ("οὗτος", "G5024"): "G5024 ταὐτά means 'in the same way'; ταῦτα is G5023.",
    ("δεκαοκτώ", "G1176"): "G1176 is δέκα ('ten'), not δέκα ὀκτώ ('eighteen').",
    ("ὑπερλίαν", "G5244"): "G5244 is ὑπερήφανος; ὑπερλίαν is 'exceedingly'.",
    ("Τίτιος", "G2459"): "G2459 is Ἰοῦστος (Justus), not Τίτιος (Titius).",
    ("αὐχέω", "G3166"): "G3166 head is μεγαλαυχέω; relation to αὐχέω is not documented in the dictionary.",
    ("βελόνη", "G4476"): "G4476 is ῥαφίς ('needle'); βελόνη is a different lexeme.",
    ("διαυγής", "G1307"): "G1307 is διαφανής; διαυγής is a different adjective.",
    ("διόρθωμα", "G2735"): "G2735 is κατόρθωμα; διόρθωμα is a different compound.",
    ("δοκιμασία", "G1381"): "G1381 is the verb δοκιμάζω, not the noun δοκιμασία.",
    ("δυσφημέω", "G987"): "G987 is βλασφημέω; δυσφημέω is a different verb.",
    ("εἰ", "G2229"): "G2229 is ἦ ('truly'); εἰ is a different particle.",
    ("οἰκετεία", "G2322"): "G2322 is θεραπεία; οἰκετεία is a different noun.",
    ("παρεμβάλλω", "G4016"): "G4016 is περιβάλλω; παρεμβάλλω is a different compound.",
    ("πορρώτερον", "G4183"): "G4183 is πολύς; πορρώτερον is from πόρρω.",
    ("πραϋπαθία", "G4236"): "G4236 is πρᾳότης; πραϋπαθία is a different noun.",
    ("προπάτωρ", "G3962"): "G3962 is πατήρ; προπάτωρ ('forefather') is G4269.",
    ("προσκλίνομαι", "G4347"): "G4347 is προσκολλάω; προσκλίνομαι is a different verb.",
    ("συναλλάσσω", "G4900"): "G4900 is συνελαύνω; συναλλάσσω is a different verb.",
    ("συνεπιτίθεμαι", "G4934"): "G4934 is συντίθεμαι; συνεπιτίθεμαι is a different compound.",
    ("ταπεινόφρων", "G5391"): "G5391 is φιλόφρων; ταπεινόφρων is a different adjective.",
    ("ἀναπηδάω", "G450"): "G450 is ἀνίστημι; ἀναπηδάω is a different verb.",
    ("ἐγκαυχάομαι", "G2620"): "G2620 is κατακαυχάομαι; ἐγκαυχάομαι is a different compound.",
    ("ἐκβαίνω", "G1831"): "G1831 is ἐξέρχομαι; ἐκβαίνω is G1607.",
    ("ἐπισκευάζομαι", "G643"): "G643 is ἀποσκευάζω; ἐπισκευάζομαι is a different verb.",
    ("ἱερόθυτος", "G1494"): "G1494 is εἰδωλόθυτον; ἱερόθυτος is a different adjective.",
    ("ὀλιγοπιστία", "G570"): "G570 is ἀπιστία; ὀλιγοπιστία is a different noun.",
    ("ὁμίχλη", "G3507"): "G3507 is νεφέλη ('cloud'); ὁμίχλη is 'mist'.",
    ("ὑπόλειμμα", "G2640"): "G2640 is κατάλειμμα; ὑπόλειμμα is a different compound.",
    ("ῥυπαρεύω", "G4510"): "G4510 is ῥυπόω; ῥυπαρεύω is a different derived verb.",
    ("παρεδρεύω", "G4332"): "G4332 is προσεδρεύω; παρεδρεύω is a different compound.",
    ("κρυφαῖος", "G2927"): "G2927 is κρυπτός; κρυφαῖος is an unverified related adjective.",
    ("ἀμφιάζω", "G294"): "G294 is ἀμφιέννυμι; relation of ἀμφιάζω is not documented.",
    ("ἐπεισέρχομαι", "G1904"): "G1904 is ἐπέρχομαι; ἐπεισέρχομαι is a different compound.",
    ("Ἰησοῦς", "G2499"): "G2499 is Ἰωσή; SBLGNT Ἰησοῦ is a textual name variant in the genealogy.",
    ("Ἀδμίν", "G689"): "G689 is Ἀράμ; SBLGNT Ἀδμίν is a textual name variant in the genealogy.",
    ("Ἀσάφ", "G760"): "G760 is Ἀσά; SBLGNT Ἀσάφ is a textual name variant in the genealogy.",
}

MACULA_SOURCE_REJECTED: dict[tuple[str, str, str], str] = {
    ("ἀπολύω", "ἀπολείπω", "G620"): "MACULA lemma ἀπολείπω conflicts with source lemma ἀπολύω.",
    ("καταβιβάζω", "καταβαίνω", "G2597"): "MACULA lemma καταβαίνω conflicts with source lemma καταβιβάζω.",
    ("ἔρχομαι", "ἄρχω", "G757"): "MACULA lemma ἄρχω conflicts with source lemma ἔρχομαι.",
    ("προορίζω", "προοράω", "G4275"): "MACULA lemma προοράω conflicts with source lemma προορίζω.",
    ("ἀνέχομαι", "ἀναιρέω", "G337"): "MACULA lemma ἀναιρέω conflicts with source lemma ἀνέχομαι.",
}

MACULA_SOURCE_ACCEPTED: dict[tuple[str, str, str], tuple[str, str]] = {
    ("αὐτός", "ἑαυτοῦ", "G848"): (
        "cross_source_reflexive_autos",
        "MACULA lemmatizes αὐτός forms under ἑαυτοῦ with Strong's G848; "
        "MorphGNT source lemma αὐτός is preserved. Explicit cross-source convention.",
    ),
    ("ὑπερβαίνω", "ὑπερβάλλω", "G5233"): (
        "source_entry_exact_macula_lemma_annotation_error",
        "Source lemma ὑπερβαίνω and Strong's G5233 entry ὑπερβαίνω agree; MACULA "
        "lemma ὑπερβάλλω is an annotation discrepancy that does not control the entry.",
    ),
}


def _fold(value: str) -> str:
    text = unicodedata.normalize("NFC", str(value or "").strip())
    return text


def _norm(value: str) -> str:
    return normalize_script_form(value, language="greek").replace(" ", "")


def _identity(value: str) -> str:
    return normalize_lemma_identity(value, language="greek")


_GREEK_VOWELS = set("αεηιουω")
_GREEK_ENDINGS = tuple(
    sorted(
        {
            "ουσι", "ουσιν", "εσθαι", "ομενοσ", "ομενη", "ομενον", "ομενου",
            "ομενησ", "ομενων", "μενοσ", "μενη", "μενον", "μενου", "μενησ",
            "μενων", "θηναι", "θησεται", "θησονται", "ουμαι", "εσαι", "εται",
            "ομεθα", "εσθε", "ονται", "ομαι", "ασθαι", "εισθαι", "εων",
            "οντων", "ουσασ", "οντασ", "οντεσ", "ουσα", "οντοσ", "ουσησ",
            "οντι", "οντα", "ονεσ", "ονοσ", "εωσ", "εων", "ευς", "εα",
            "εισ", "ειν", "ησ", "οσ", "ασ", "εσ", "ουσ", "οισ", "αισ",
            "ου", "ων", "οι", "αι", "ον", "ην", "αν", "εν", "ω", "η",
            "α", "ε", "ο", "ι", "υ", "σ", "μι", "ναι",
        },
        key=len,
        reverse=True,
    )
)


def _stems(value: str) -> set[str]:
    normalized = _norm(value)
    stems = {normalized}
    for ending in _GREEK_ENDINGS:
        if normalized.endswith(ending) and len(normalized) - len(ending) >= 3:
            stems.add(normalized[: -len(ending)])
    # A second pass handles stacked endings such as -ουσα + -ς or -ομεν + -ος.
    for stem in list(stems):
        for ending in _GREEK_ENDINGS:
            if stem.endswith(ending) and len(stem) - len(ending) >= 3:
                stems.add(stem[: -len(ending)])
    return stems


def _skeleton(value: str) -> str:
    return "".join(ch for ch in _norm(value) if ch not in _GREEK_VOWELS)


def _edit_distance(left: str, right: str) -> int:
    if left == right:
        return 0
    if not left:
        return len(right)
    if not right:
        return len(left)
    previous = list(range(len(right) + 1))
    for i, left_char in enumerate(left, start=1):
        current = [i]
        for j, right_char in enumerate(right, start=1):
            current.append(
                min(
                    previous[j] + 1,
                    current[j - 1] + 1,
                    previous[j - 1] + (left_char != right_char),
                )
            )
        previous = current
    return previous[-1]


def _devoiced_geminate(value: str) -> str:
    output: list[str] = []
    for ch in _norm(value):
        if output and output[-1] == ch and ch in "βγδζθκλμνξπρσ τφχψ".replace(" ", ""):
            continue
        output.append(ch)
    return "".join(output)


_PARTICLES = (
    "ουδ", "ουκ", "ουχ", "μηδ", "μηκ", "τοι", "γε", "δε", "τε", "ρα",
    "νυν", "επει", "και",
)

_PARADIGM_FAMILIES: tuple[tuple[str, set[str], set[str], str], ...] = (
    (
        "first_person_pronoun",
        {"ἐγώ", "ἐμοῦ", "ἐμοί", "ἐμέ", "μοῦ", "μοί", "μέ", "ἡμεῖς", "ἡμῶν", "ἡμῖν", "ἡμᾶς"},
        {"G1473", "G1691", "G1698", "G1700", "G3427", "G3165", "G3450", "G2249", "G2257", "G2254", "G2248"},
        "Different case/number forms of the first-person Greek pronoun paradigm.",
    ),
    (
        "second_person_pronoun",
        {"σύ", "σοῦ", "σοί", "σέ", "ὑμεῖς", "ὑμῶν", "ὑμῖν", "ὑμᾶς"},
        {"G4771", "G4675", "G4671", "G4571", "G5210", "G5216", "G5213", "G5209"},
        "Different case/number forms of the second-person Greek pronoun paradigm.",
    ),
    (
        "demonstrative_paradigm",
        {"οὗτος", "τοῦτο", "ταῦτα", "τούτου", "τούτῳ", "τοῦτον", "τούτων", "τούτοις", "τούτους", "ταύτῃ", "ταύταις", "τουτέστι"},
        {"G3778", "G5023", "G5120", "G5123", "G5124", "G5125", "G5126", "G5127", "G5128", "G5129", "G5130", "G5025", "G5026"},
        "Different case/gender forms of the demonstrative οὗτος paradigm.",
    ),
    (
        "eimi_paradigm",
        {"εἰμί", "ἐστί", "ἦν", "ἔσομαι", "ὤν", "εἰσί", "εἶναι", "ἐστέ", "εἶ", "ὦ", "ἐσμέν", "ἤμην", "ἔστω", "εἴην", "ἴσθι"},
        {"G1488", "G1498", "G1510", "G1511", "G1526", "G2070", "G2071", "G2075", "G2076", "G2077", "G2252", "G2258", "G2277", "G2468", "G5600", "G5607"},
        "Inflected forms of the Greek verb εἰμί ('to be').",
    ),
    (
        "lego_paradigm",
        {"λέγω"},
        {"G2036", "G2046", "G3004", "G4483"},
        "Strong's assigns separate numbers to suppletive present/aorist/future stems of λέγω.",
    ),
)


class GreekLemmaClassifier:
    """Classify Greek source-to-entry lemma relationships."""

    def __init__(self, dictionary_path: str | Path | None = None) -> None:
        self.dictionary_entries: dict[str, str] = {}
        self.dictionary_sees: dict[str, set[str]] = {}
        if dictionary_path is not None:
            self._load_dictionary(Path(dictionary_path))

    def _load_dictionary(self, path: Path) -> None:
        if not path.is_file():
            return
        root = ET.parse(path).getroot()
        for entry in root.iter():
            if not str(entry.tag).endswith("entry"):
                continue
            number_text = ""
            for child in entry:
                if str(child.tag).endswith("strongs") and str(child.text or "").strip().isdigit():
                    number_text = str(child.text or "").strip()
                    break
            if not number_text:
                number_text = str(entry.attrib.get("strongs") or "").strip()
            if not number_text.isdigit():
                continue
            number = f"G{int(number_text)}"
            lemma = ""
            for child in entry:
                if str(child.tag).endswith("greek"):
                    lemma = str(child.attrib.get("unicode") or "").strip()
                    break
            if lemma:
                self.dictionary_entries[number] = lemma
            sees: set[str] = set()
            for child in entry.iter():
                if str(child.tag).endswith("see") or str(child.tag).endswith("strongsref"):
                    target = str(child.attrib.get("strongs") or "").strip()
                    if target.isdigit():
                        sees.add(f"G{int(target)}")
            if sees:
                self.dictionary_sees[number] = sees

    def _see_closure(self, strongs: str, depth: int = 3) -> set[str]:
        seen: set[str] = set()
        frontier = set(self.dictionary_sees.get(strongs, set()))
        for _ in range(depth):
            if not frontier:
                break
            current = frontier - seen
            seen.update(current)
            frontier = set()
            for item in current:
                frontier.update(self.dictionary_sees.get(item, set()))
        return seen

    def classify_source_vs_macula(
        self,
        source_lemma: str,
        macula_lemma: str,
        strongs_number: str,
    ) -> LemmaCompatibility:
        source = _fold(source_lemma)
        macula = _fold(macula_lemma)
        strongs = _normalize_strongs(strongs_number)
        if not macula or macula == source:
            return LemmaCompatibility("exact", True, "MACULA lemma equals source lemma.")
        rejected = MACULA_SOURCE_REJECTED.get((source, macula, strongs))
        if rejected:
            return LemmaCompatibility("incompatible_cross_source_lemma", False, rejected)
        accepted = MACULA_SOURCE_ACCEPTED.get((source, macula, strongs))
        if accepted:
            return LemmaCompatibility(accepted[0], True, accepted[1])
        general = self._classify_pair(source, macula, strongs, context="cross_source")
        if general.accepted:
            return general
        return LemmaCompatibility(
            "incompatible_cross_source_lemma",
            False,
            f"MACULA lemma {macula} is not a documented form of source lemma {source}.",
        )

    def classify_mapping(
        self,
        source_lemma: str,
        strongs_number: str,
        entry_lemma: str,
        *,
        macula_lemma: str | None = None,
    ) -> LemmaCompatibility:
        source = _fold(source_lemma)
        entry = _fold(entry_lemma)
        strongs = _normalize_strongs(strongs_number)
        rejected = REJECTED_OVERRIDES.get((source, strongs))
        if rejected:
            return LemmaCompatibility("incompatible_lexical_assignment", False, rejected)
        if not entry:
            return LemmaCompatibility("dictionary_entry_missing_lemma", False, "Dictionary entry has no lemma.")
        if source == entry:
            return LemmaCompatibility("exact", True, "Source lemma equals dictionary entry lemma.")
        accepted = ACCEPTED_OVERRIDES.get((source, strongs))
        if accepted:
            return LemmaCompatibility(accepted[0], True, accepted[1])
        general = self._classify_pair(source, entry, strongs, context="mapping")
        if general.accepted:
            return general
        return LemmaCompatibility(
            "unclassified_lemma_mismatch",
            False,
            f"Source lemma {source} has no documented compatibility with dictionary "
            f"entry {entry} ({strongs}).",
        )

    def _classify_pair(
        self,
        source: str,
        target: str,
        strongs: str,
        *,
        context: str,
    ) -> LemmaCompatibility:
        if _identity(source) == _identity(target) or _norm(source) == _norm(target):
            return LemmaCompatibility(
                "normalized_script",
                True,
                "Lemmas differ only in accents, case, punctuation, or script normalization.",
            )
        # Documented dictionary see/strongsref relationship between the entry and
        # another form does not by itself prove a lemma match; only use it when
        # the source lemma is the head/alternate recorded by the dictionary.
        entry_from_dictionary = self.dictionary_entries.get(strongs)
        if context == "mapping" and entry_from_dictionary:
            dictionary_norm = _norm(entry_from_dictionary)
            if dictionary_norm == _norm(target) and _norm(source) == _norm(target):
                return LemmaCompatibility("exact", True, "Matches dictionary headword.")

        if " " in target.strip():
            parts = [_norm(part) for part in target.split() if _norm(part)]
            for part in parts:
                if len(_norm(source)) >= 2 and (
                    _norm(source) == part
                    or part.endswith(_norm(source))
                    or part.startswith(_norm(source))
                    or _norm(source).startswith(part)
                ):
                    return LemmaCompatibility(
                        "multiword_strongs_headword",
                        True,
                        f"Source lemma matches a component of the multiword Strong's headword '{target}'.",
                    )

        source_stems = _stems(source)
        target_stems = _stems(target)
        shared = {stem for stem in source_stems & target_stems if len(stem) >= 3}
        if shared:
            return LemmaCompatibility(
                "dictionary_inflection",
                True,
                "Source and dictionary lemmas share the same stripped stem.",
            )

        for family_name, family_lemmas, family_strongs, evidence in _PARADIGM_FAMILIES:
            if strongs in family_strongs and (
                _identity(source) in {_identity(item) for item in family_lemmas}
                or _identity(target) in {_identity(item) for item in family_lemmas}
            ):
                category = (
                    "pronoun_paradigm"
                    if family_name.endswith("_person_pronoun")
                    else "inflection_paradigm"
                )
                return LemmaCompatibility(
                    category,
                    True,
                    evidence,
                )

        source_norm = _norm(source)
        target_norm = _norm(target)
        if source[:1].isupper() or target[:1].isupper():
            if _edit_distance(source_norm, target_norm) <= max(
                1,
                min(
                    3,
                    (max(len(source_norm), len(target_norm)) + 2) // 3,
                ),
            ):
                return LemmaCompatibility(
                    "proper_name_variant",
                    True,
                    "Proper-name spelling variants with a bounded edit distance.",
                )

        if _edit_distance(source_norm, target_norm) <= 1 and max(
            len(source_norm), len(target_norm)
        ) >= 5:
            return LemmaCompatibility(
                "orthographic_variant",
                True,
                "Source and dictionary lemmas differ by one orthographic character.",
            )

        if _skeleton(source) and _skeleton(source) == _skeleton(target) and len(_skeleton(source)) >= 4:
            return LemmaCompatibility(
                "orthographic_variant",
                True,
                "Source and dictionary lemmas share the same consonantal skeleton.",
            )
        if _devoiced_geminate(source) == _devoiced_geminate(target):
            return LemmaCompatibility(
                "orthographic_variant",
                True,
                "Source and dictionary lemmas differ only by consonant gemination.",
            )
        for suffix in ("γε", "δε", "τε", "περ", "ρα", "νυν"):
            if source_norm == target_norm + suffix or target_norm == source_norm + suffix:
                return LemmaCompatibility(
                    "particle_compound",
                    True,
                    f"One lemma is the other with the attached particle -{suffix}.",
                )
        for prefix in _PARTICLES:
            if (
                source_norm.startswith(prefix)
                and source_norm[len(prefix):] == target_norm
                and len(target_norm) >= 3
            ):
                return LemmaCompatibility(
                    "particle_compound",
                    True,
                    f"Source lemma is a particle compound prefixed with {prefix}-.",
                )
        for prefix in (
            "αντι", "απο", "δια", "επεισ", "επι", "κατα", "μετα", "παρα",
            "περι", "προσ", "προ", "συν", "υπερ", "υπο", "ανα", "αμφι", "εκ",
            "εν", "εις",
        ):
            if source_norm.startswith(prefix):
                remainder = source_norm[len(prefix):]
                if remainder == target_norm or (
                    {stem for stem in _stems(remainder) if len(stem) >= 3} & target_stems
                ):
                    return LemmaCompatibility(
                        "prefixed_variant",
                        True,
                        f"Source lemma is a compound of dictionary lemma with prefix {prefix}-.",
                    )
            if target_norm.startswith(prefix) and source_norm == target_norm[len(prefix):]:
                return LemmaCompatibility(
                    "prefixed_variant",
                    True,
                    f"Dictionary lemma is a compound of source lemma with prefix {prefix}-.",
                )

        if target_norm and source_norm.startswith(target_norm) and len(target_norm) >= 4:
            return LemmaCompatibility(
                "dictionary_headword_variant",
                True,
                "Source lemma is an expanded form of the dictionary headword.",
            )
        return LemmaCompatibility("unclassified_lemma_mismatch", False, "")


def _normalize_strongs(value: str) -> str:
    raw = str(value or "").strip().upper()
    match = re.fullmatch(r"G?0*(\d+)", raw)
    if not match:
        return raw
    return f"G{int(match.group(1))}"


def classify_greek_rows(
    classifier: GreekLemmaClassifier,
    *,
    source_lemma: str,
    strongs_number: str,
    entry_lemma: str,
    macula_lemma: str = "",
) -> tuple[LemmaCompatibility, LemmaCompatibility | None]:
    """Return mapping classification and cross-source classification."""

    mapping = classifier.classify_mapping(
        source_lemma,
        strongs_number,
        entry_lemma,
        macula_lemma=macula_lemma,
    )
    cross = None
    if macula_lemma and macula_lemma.strip() != source_lemma.strip():
        cross = classifier.classify_source_vs_macula(
            source_lemma, macula_lemma, strongs_number
        )
    return mapping, cross

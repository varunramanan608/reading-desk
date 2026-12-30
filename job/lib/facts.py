"""The facts line and the quoted sentence of a card. Plain rules: no AI, no network, no clock.

    card_facts(paper) -> {"facts": [short strings], "q": {"k": ..., "s": ...} or None, "flag": text or None}

`paper` is a dict in the job's shape. Only these fields are read: title, abstract (PubMed's
sections, or one string), pubtypes, notices, preprint and source.

facts   up to five short strings, always in this order, each one optional:
        design, participants, intervention or task, target, signal.
q       one sentence copied character for character from the abstract.
        "k" is "Result" (the finding the study was built to show, with a number and a direction,
        or an explicit null such as "was not superior to sham") or "Authors conclude" (a conclusion).
flag    at most one: retracted, replaced or corrected; else "Preprint"; else "Single case".

THE ONE RULE: a blank is right, a wrong word is a fault. Every rule below prints something only
when the paper says it in so many words. When two readings are possible it prints nothing.
If you repair a rule, keep it that way: a card with fewer facts is still a good card.

What that means in practice:
  design        reviews, viewpoints, frameworks, methods papers, letters and protocols are named
                as such and get no number. One described patient is "Single case". "Randomised"
                needs the paper's own words: PubMed's label alone, other people's trials, a trial
                still to come and a "nonrandomised" study never give it. The bare word "cohort"
                is never printed. "Sham-controlled" is not said of a study that says it had no
                sham control, "series" not of a study with a comparison group, "animal study"
                not of work on cultured tissue or slices alone.
  participants  only the study's own total, with number words read ("Forty-seven"). Not an arm,
                not a comparison group alone, not people screened, not the larger group the
                sample was drawn from ("Of 213 patients, 81 ..."), not a reference dataset, not
                tissue samples, and nothing at all from a retracted or replaced abstract.
  intervention  only what the title names. An abbreviation counts only if the paper spells it out.
                A protocol made of several patterns is not named by one of them.
  target        only a place tied to the stimulation, lesion or recording by the words around it,
                and all of a list or none of it.
  signal        only what the paper says it recorded, in the paper's own words: "resting-state
                functional connectivity" alone is not fMRI.
  sentence      the headline finding, or none. In a study with groups that is the first finding
                that sets the groups against each other; never one arm alone, a part of the
                sample, the groups before treatment, or a correlation. In a study without groups
                it is the first finding reported, and only if the rules can tell what it is.
                When the headline has no number, or cannot be quoted (over 60 words, TeX, broken
                markup, or it leans on the sentence before: "These proportions ..."), a lesser
                finding never stands in for it: the conclusion is shown as "Authors conclude".

How to read this file: section 1 holds the word lists (the part most likely to need a new
entry), section 2 the text tools, sections 3 to 7 one slot each, section 8 the sentence,
section 9 the flag and section 10 puts them together. card_slots(paper) gives the same answer
with the slots by name, which is what tests and repairs should read. tests/test_facts.py holds
one invented abstract for every mistake these rules once made.
"""
import html
import re

# ====================================================================== 1. Word lists
#
# Each entry: (what the card prints, the full name as a regular expression, abbreviations).
# An abbreviation is believed only when the paper also writes the full name somewhere, because
# VTA is also "volume of tissue activated", ERP is also "event-related potential" and DBS is
# also "dried blood spot". The few abbreviations in SAFE_SHORT have one meaning in this field.

INTERVENTIONS = [
    ('closed-loop DBS', r'closed[- ]loop (?:deep[- ]brain[- ]stimulation|DBS)', []),
    ('adaptive DBS', r'adaptive (?:deep[- ]brain[- ]stimulation|DBS)', ['aDBS']),
    ('DBS', r'deep[- ]brain[- ]stimulat\w+', ['DBS']),
    ('deep TMS', r'deep (?:repetitive )?transcranial magnetic stimulat\w+|deep r?TMS\b|\bH-?coil|\bH[17][- ]coil', ['dTMS']),
    ('rTMS', r'repetitive transcranial magnetic stimulat\w+|repetitive TMS\b', ['rTMS']),
    ('iTBS', r'intermittent theta[- ]burst(?: stimulat\w+)?', ['iTBS']),
    ('cTBS', r'continuous theta[- ]burst(?: stimulat\w+)?', ['cTBS']),
    ('theta burst stimulation', r'theta[- ]burst stimulat\w+', ['TBS']),
    ('TMS', r'transcranial magnetic stimulat\w+', ['TMS']),
    ('HD-tDCS', r'high[- ]definition transcranial direct[- ]current stimulat\w+', ['HD-tDCS']),
    ('tDCS', r'transcranial direct[- ]current stimulat\w+', ['tDCS']),
    ('tACS', r'transcranial alternating[- ]current stimulat\w+', ['tACS']),
    ('tRNS', r'transcranial random[- ]noise stimulat\w+', ['tRNS']),
    ('transcranial electrical stimulation', r'transcranial electric(?:al)? stimulat\w+', ['tES']),
    ('temporal interference stimulation', r'temporal(?:ly)?[- ]interfer\w+(?: (?:electrical |brain |transcranial )*stimulat\w+)?', []),
    ('focused ultrasound', r'(?:(?:low[- ]intensity|transcranial|MR[- ]guided|MRI[- ]guided|magnetic resonance[- ]guided) )*focused ultrasound', ['MRgFUS', 'tFUS', 'LIFU', 'FUS']),
    ('transcranial pulse stimulation', r'transcranial pulse stimulat\w+', ['TPS']),
    ('ECT', r'electroconvulsive (?:therapy|treatment)', ['ECT']),
    ('magnetic seizure therapy', r'magnetic seizure therapy', ['MST']),
    ('taVNS', r'transcutaneous (?:auricular |cervical )?vag(?:us|al) nerve stimulat\w+', ['taVNS', 'tVNS']),
    ('VNS', r'vag(?:us|al) nerve stimulat\w+', ['VNS']),
    ('trigeminal nerve stimulation', r'trigeminal nerve stimulat\w+', ['TNS']),
    ('spinal cord stimulation', r'spinal cord stimulat\w+', ['SCS']),
    ('responsive neurostimulation', r'responsive neurostimulat\w+', ['RNS']),
    ('motor cortex stimulation', r'motor cortex stimulat\w+', ['MCS']),
    ('capsulotomy', r'capsulotom(?:y|ies)', []),
    ('cingulotomy', r'cingulotom(?:y|ies)', []),
    ('subcaudate tractotomy', r'subcaudate tractotom(?:y|ies)', []),
    ('limbic leucotomy', r'limbic leu[ck]otom(?:y|ies)', []),
    ('thalamotomy', r'thalamotom(?:y|ies)', []),
    ('pallidotomy', r'pallidotom(?:y|ies)', []),
    ('laser ablation', r'laser interstitial thermal therap(?:y|ies)|laser ablation', ['LITT']),
    ('radiosurgery', r'(?:gamma[- ]knife|stereotactic) radiosurgery', []),
    ('neurofeedback', r'neurofeedback', []),
    ('esketamine', r'esketamine', []),
    ('ketamine', r'ketamine', []),
    ('psilocybin', r'psilocybin', []),
    ('MDMA', r'3,4-methylenedioxymethamphetamine|\bMDMA\b', []),
    ('exposure therapy', r'exposure (?:and|with|plus) (?:response|ritual) prevention(?: therapy)?|exposure[- ]based (?:therapy|treatment)|exposure therapy', ['ERP', 'EX/RP', 'ExRP']),
    ('CBT', r'cognitive[- ]behaviou?ral (?:therapy|treatment)', ['CBT']),
    ('SSRIs', r'selective serotonin reuptake inhibitors?', ['SSRIs', 'SSRI']),
    ('optogenetics', r'optogenetic\w*', []),
    ('chemogenetics', r'chemogenetic\w*', ['DREADDs', 'DREADD']),
    ('microstimulation', r'(?:intracortical )?microstimulation', ['ICMS']),
    ('intracranial stimulation', r'(?:direct|intracranial) (?:electrical |cortical |brain )+stimulat\w+', []),
    ('photobiomodulation', r'photobiomodulation', []),
    ('transcranial ultrasound', r'transcranial ultrasound(?: stimulat\w+)?', ['TUS']),
    ('electroacupuncture', r'electroacupuncture', []),
    ('acupuncture', r'acupuncture', []),
    ('electrical stimulation', r'electrical stimulat\w+', []),
]
# An intervention is named on the card only when the title names it: one that the abstract
# mentions in passing is usually the background, or one treatment among several. The two
# laboratory tools below are the exception, because titles of circuit studies rarely name them.
FROM_THE_ABSTRACT = set(['optogenetics', 'chemogenetics'])
# Tools and loose names are never shown as the partner in "A with B".
NEVER_A_PARTNER = set(['optogenetics', 'chemogenetics', 'microstimulation', 'electrical stimulation',
                       'intracranial stimulation'])
# A more exact name replaces a looser one when both are found.
NARROWER = {'TMS': ['rTMS', 'iTBS', 'cTBS', 'deep TMS', 'theta burst stimulation'],
            'rTMS': ['iTBS', 'cTBS', 'deep TMS', 'theta burst stimulation'],
            'theta burst stimulation': ['iTBS', 'cTBS'],
            'DBS': ['adaptive DBS', 'closed-loop DBS'],
            'tDCS': ['HD-tDCS'],
            'VNS': ['taVNS'],
            'acupuncture': ['electroacupuncture'],
            'electrical stimulation': ['DBS', 'adaptive DBS', 'closed-loop DBS', 'intracranial stimulation', 'microstimulation',
                                       'temporal interference stimulation'],
            'laser ablation': ['capsulotomy', 'cingulotomy'],
            'radiosurgery': ['capsulotomy', 'cingulotomy', 'thalamotomy'],
            'focused ultrasound': ['capsulotomy', 'thalamotomy']}

TASKS = [
    ('two-step task', r'two[- ](?:step|stage) (?:decision[- ]making |sequential |decision |Markov |reinforcement[- ]learning )*task'),
    ('stop-signal task', r'stop[- ]signal(?: reaction time)? (?:task|paradigm)'),
    ('go/no-go task', r'go[/ -]no-?go (?:task|paradigm)'),
    ('Stroop task', r'stroop(?: colou?r[- ]word)? (?:task|test|paradigm|interference)'),
    ('flanker task', r'flanker (?:task|paradigm)'),
    ('n-back task', r'\bn-back (?:task|paradigm)'),
    ('reversal learning task', r'(?:probabilistic )?reversal[- ]learning (?:task|paradigm)'),
    ('Iowa gambling task', r'iowa gambling task'),
    ('monetary incentive delay task', r'monetary incentive delay(?: task)?'),
    ('delay discounting task', r'(?:delay|temporal)[- ]discounting (?:task|paradigm)'),
    ('Pavlovian-instrumental transfer', r'pavlovian[- ](?:to[- ])?instrumental transfer'),
    ('fear conditioning', r'fear conditioning(?: (?:task|paradigm))?'),
    ('fear extinction', r'fear extinction(?: (?:task|paradigm|learning|training))?'),
    ('approach-avoidance conflict task', r'approach[- ]avoidance(?: conflict)? (?:task|paradigm)'),
    ('Wisconsin card sorting test', r'wisconsin card sorting (?:test|task)'),
    ('set-shifting task', r'(?:attentional )?set[- ]shifting (?:task|paradigm)'),
    ('bandit task', r'(?:(?:two|three|four|multi)[- ]armed |restless )?bandit (?:task|paradigm)'),
    ('symptom provocation', r'symptom[- ]provocation(?: (?:task|paradigm))?'),
    ('oddball task', r'oddball (?:task|paradigm)'),
    ('Simon task', r'\bsimon task'),
    ('task switching', r'task[- ]switching (?:task|paradigm)'),
    ('beads task', r'beads task'),
    ('balloon analogue risk task', r'balloon analog(?:ue)? risk task'),
    ('effort-based decision task', r'effort[- ]based decision[- ]making (?:task|paradigm)|effort expenditure for rewards task'),
    ('probabilistic learning task', r'probabilistic (?:reward |selection |instrumental |reinforcement )?(?:learning )?task'),
    ('reinforcement learning task', r'reinforcement[- ]learning task'),
    ('working memory task', r'working[- ]memory (?:task|paradigm)'),
    ('five-choice serial reaction time task', r'(?:five|5)[- ]choice serial reaction time task'),
    ('conditioned place preference', r'conditioned place preference'),
    ('self-administration', r'(?:cocaine|heroin|alcohol|ethanol|nicotine|morphine|oxycodone|fentanyl|methamphetamine|drug|opioid|sucrose|food) self[- ]administration'),
    ('gambling task', r'gambling task'),
]

TARGETS = [
    ('ventral capsule/ventral striatum', r'ventral (?:internal )?capsule(?: ?/ ?| and (?:the )?|-)ventral striatum', ['VC/VS']),
    ('anterior limb of internal capsule', r'anterior limbs? of (?:the )?internal capsules?|anterior internal capsule', ['ALIC']),
    ('ventral capsule', r'ventral (?:internal )?capsule', []),
    ('internal capsule', r'internal capsule', []),
    ('nucleus accumbens', r'nucleus accumbens', ['NAc', 'NAcc']),
    ('ventral striatum', r'ventral striatum', ['VS']),
    ('bed nucleus of the stria terminalis', r'bed nucleus of (?:the )?stria terminalis', ['BNST', 'BST']),
    ('subthalamic nucleus', r'subthalamic nucle(?:us|i)', ['STN']),
    ('globus pallidus internus', r'globus pallidus (?:internus|interna|pars interna)|internal (?:segment of the )?globus pallidus|internal pallidum', ['GPi']),
    ('globus pallidus externus', r'globus pallidus (?:externus|externa|pars externa)|external globus pallidus', ['GPe']),
    ('subcallosal cingulate', r'subcallosal cingulate(?: cortex| gyrus| white matter)?', ['SCC']),
    ('subgenual cingulate', r'subgenual (?:anterior )?cingulate(?: cortex)?', ['sgACC']),
    ('medial forebrain bundle', r'(?:supero-?lateral (?:branch of the )?)?medial forebrain bundle', ['slMFB', 'MFB']),
    ('ventral tegmental area', r'ventral tegmental area', ['VTA']),
    ('lateral habenula', r'lateral habenula', ['LHb']),
    ('habenula', r'habenula', []),
    ('inferior thalamic peduncle', r'inferior thalamic peduncle', ['ITP']),
    ('dorsal anterior cingulate cortex', r'dorsal anterior cingulate(?: cortex)?', ['dACC']),
    ('anterior cingulate cortex', r'anterior cingulate(?: cortex)?', ['ACC']),
    ('DLPFC', r'dorso-?lateral pre-?frontal cort(?:ex|ices)', ['DLPFC', 'dlPFC']),
    ('DMPFC', r'dorso-?medial pre-?frontal cort(?:ex|ices)', ['DMPFC', 'dmPFC']),
    ('vmPFC', r'ventro-?medial pre-?frontal cort(?:ex|ices)', ['vmPFC', 'VMPFC']),
    ('medial prefrontal cortex', r'medial pre-?frontal cort(?:ex|ices)', ['mPFC']),
    ('VLPFC', r'ventro-?lateral pre-?frontal cort(?:ex|ices)', ['VLPFC', 'vlPFC']),
    ('prefrontal cortex', r'pre-?frontal cort(?:ex|ices)', ['PFC']),
    ('orbitofrontal cortex', r'orbito-?frontal cort(?:ex|ices)', ['OFC']),
    ('preSMA', r'pre-?supplementary motor area', ['preSMA', 'pre-SMA']),
    ('SMA', r'supplementary motor area', ['SMA']),
    ('premotor cortex', r'pre-?motor cortex', []),
    ('motor cortex', r'(?:primary )?motor cortex', ['M1', 'MC']),
    ('somatosensory cortex', r'(?:primary )?somatosensory cortex', ['S1']),
    ('visual cortex', r'(?:primary )?visual cortex|occipital cortex', ['V1']),
    ('auditory cortex', r'auditory cortex', []),
    ('posterior parietal cortex', r'posterior parietal cort(?:ex|ices)', ['PPC']),
    ('inferior parietal lobule', r'inferior parietal (?:lobule|cortex)', ['IPL']),
    ('temporoparietal junction', r'temporo-?parietal junction', ['TPJ', 'rTPJ']),
    ('superior frontal gyrus', r'superior frontal gyrus', ['SFG']),
    ('precuneus', r'precuneus', []),
    ('anterior insula', r'anterior insula(?:r cortex)?', []),
    ('insula', r'insula(?:r cortex)?', []),
    ('basolateral amygdala', r'basolateral amygdala', ['BLA']),
    ('central amygdala', r'central (?:nucleus of the )?amygdala', ['CeA']),
    ('amygdala', r'amygdala', []),
    ('ventral hippocampus', r'ventral hippocamp(?:us|i)', []),
    ('dorsal hippocampus', r'dorsal hippocamp(?:us|i)', []),
    ('hippocampus', r'hippocamp(?:us|i)', []),
    ('anterior nucleus of the thalamus', r'anterior (?:thalamic nucleus|nucleus of (?:the )?thalamus)', ['ANT']),
    ('centromedian thalamus', r'centro-?median(?:[- ]parafascicular)? (?:nucleus|thalam\w+|complex)|centro-?median nucleus of the thalamus', ['CM-Pf']),
    ('ventral intermediate nucleus', r'ventral intermediate nucleus|ventralis intermedius', ['VIM', 'Vim']),
    ('mediodorsal thalamus', r'medio-?dorsal (?:thalamus|thalamic nucleus|nucleus of the thalamus)', []),
    ('paraventricular thalamus', r'paraventricular (?:nucleus of the )?thalam\w+', ['PVT']),
    ('medial geniculate body', r'medial geniculate (?:body|nucleus)', ['MGB']),
    ('thalamus', r'thalamus', []),
    ('pedunculopontine nucleus', r'pedunculopontine (?:nucleus|tegmental nucleus)', ['PPN']),
    ('zona incerta', r'zona incerta', []),
    ('nucleus basalis of Meynert', r'nucleus basalis(?: of meynert)?', ['NBM']),
    ('fornix', r'\bfornix', []),
    ('caudate', r'caudate(?: nucleus)?', []),
    ('putamen', r'putamen', []),
    ('dorsal striatum', r'dorsal striatum', []),
    ('dorsomedial striatum', r'dorso-?medial striatum', ['DMS']),
    ('dorsolateral striatum', r'dorso-?lateral striatum', ['DLS']),
    ('lateral hypothalamus', r'lateral hypothalam(?:us|ic area)', []),
    ('posterior hypothalamus', r'posterior hypothalam(?:us|ic area)', []),
    ('infralimbic cortex', r'infralimbic(?: cortex)?', []),
    ('prelimbic cortex', r'prelimbic(?: cortex)?', []),
    ('inferior frontal gyrus', r'inferior frontal gyrus', ['IFG']),
    ('frontopolar cortex', r'fronto-?polar cortex|frontal pole', []),
    ('locus coeruleus', r'locus co?eruleus', []),
    ('dorsal raphe', r'dorsal raphe(?: nucleus)?', []),
    ('periaqueductal gray', r'periaqueductal gr[ae]y', ['PAG']),
    ('cerebellar vermis', r'cerebellar vermis', []),
    ('cerebellum', r'cerebell(?:um|ar cortex)', []),
    ('paraventricular nucleus', r'paraventricular nucleus(?: of the hypothalamus)?', ['PVN']),
    ('ventral pallidum', r'ventral pallidum', []),
    ('lateral septum', r'lateral septum', []),
    ('claustrum', r'claustrum', []),
    ('substantia nigra', r'substantia nigra(?: pars (?:compacta|reticulata))?', []),
    ('entorhinal cortex', r'entorhinal cortex', []),
    ('dentate gyrus', r'dentate gyrus', []),
    ('nucleus reuniens', r'nucleus reuniens', []),
]
SIGNALS = [
    ('local field potentials', r'local field potentials?', ['LFP', 'LFPs']),
    ('single-neuron recordings', r'single[- ](?:unit|neuron|cell) (?:recordings?|activity|responses|spiking|firing)|single units|microelectrode recordings?', []),
    ('stereo-EEG', r'stereo-?electro-?encephalograph\w+|stereo-?EEG', ['SEEG', 'sEEG']),
    ('intracranial EEG', r'intracranial (?:EEG|electro-?encephalograph\w+)', ['iEEG']),
    ('subdural EEG', r'subdural (?:EEG|electro-?encephalograph\w+)', []),
    ('intracranial recordings', r'intracranial (?:recordings?|electrophysiolog\w+)', []),
    ('ECoG', r'electro-?corticograph\w+', ['ECoG']),
    ('TMS-EEG', r'TMS[- ]EEG', []),
    ('EEG', r'electro-?encephalograph\w+', ['EEG']),
    ('MEG', r'magneto-?encephalograph\w+', ['MEG']),
    ('resting fMRI', r'resting[- ]state (?:functional )?(?:fMRI|MRI|magnetic resonance imaging)|rs-?fMRI', []),
    ('fMRI', r'functional (?:magnetic resonance imaging|MRI)', ['fMRI']),
    ('FDG-PET', r'fluorodeoxyglucose|\bFDG[- ]PET|18F?-?FDG', []),
    ('PET', r'positron emission tomograph\w+', ['PET']),
    ('SPECT', r'single[- ]photon emission (?:computed )?tomograph\w+', ['SPECT']),
    ('diffusion MRI', r'diffusion[- ](?:weighted|tensor|spectrum|kurtosis)? ?(?:MRI|imaging|magnetic resonance imaging)|tractography', ['DTI', 'dMRI']),
    ('structural MRI', r'structural (?:MRI|magnetic resonance imaging)|voxel-based morphometry|cortical thickness', []),
    ('MR spectroscopy', r'magnetic resonance spectroscop\w+', ['MRS', '1H-MRS']),
    ('fNIRS', r'functional near[- ]infrared spectroscop\w+', ['fNIRS']),
    ('fibre photometry', r'fib(?:er|re) photometry', []),
    ('calcium imaging', r'calcium imaging|two-photon imaging', []),
    ('patch-clamp recordings', r'patch[- ]clamp|whole[- ]cell recordings?', []),
    ('skin conductance', r'skin conductance|electrodermal', []),
    ('heart rate variability', r'heart rate variability', ['HRV']),
    ('pupillometry', r'pupillometry|pupil (?:dilation|diameter|size)', []),
    ('motor evoked potentials', r'motor[- ]evoked potentials?', ['MEP', 'MEPs']),
    ('event-related potentials', r'event[- ]related potentials?', []),
]
NARROWER_SIGNAL = {'EEG': ['stereo-EEG', 'intracranial EEG', 'subdural EEG', 'TMS-EEG', 'ECoG'],
                   'fMRI': ['resting fMRI'],
                   'PET': ['FDG-PET'],
                   'intracranial recordings': ['stereo-EEG', 'intracranial EEG', 'subdural EEG', 'ECoG', 'local field potentials',
                                               'single-neuron recordings']}

# Abbreviations with one meaning in this field: believed without the full name beside them.
SAFE_SHORT = set(['rTMS', 'tDCS', 'HD-tDCS', 'iTBS', 'cTBS', 'tACS', 'tRNS', 'taVNS', 'tVNS', 'MRgFUS', 'aDBS',
                  'DLPFC', 'dlPFC', 'DMPFC', 'dmPFC', 'vmPFC', 'VMPFC', 'mPFC', 'sgACC', 'ALIC', 'BNST', 'GPi',
                  'slMFB', 'VC/VS', 'preSMA', 'pre-SMA', 'dACC', 'fMRI', 'EEG', 'MEG', 'iEEG', 'sEEG', 'SEEG',
                  'fNIRS', 'LFP', 'LFPs', 'ECoG'])

ANIMALS = [
    ('rats', r'\brats?\b'),
    ('mice', r'\bmice\b|\bmouse\b|\bmurine\b'),
    ('monkeys', r'\bmonkeys?\b|\bmacaques?\b|\bmarmosets?\b|non-?human primates?'),
    ('zebrafish', r'\bzebrafish\b'),
    ('fruit flies', r'\bdrosophila\b'),
    ('pigs', r'\bpigs?\b|\bminipigs?\b|\bswine\b'),
    ('sheep', r'\bsheep\b'),
    ('ferrets', r'\bferrets?\b'),
    ('rabbits', r'\brabbits?\b'),
    ('songbirds', r'\bzebra finch(?:es)?\b|\bsongbirds?\b'),
    ('rodents', r'\brodents?\b'),
]

PEOPLE = (r'(?:patients|participants|subjects|individuals|adults|children|adolescents|volunteers|women|men|veterans|'
          r'people|persons|youths?|students|outpatients|inpatients|cases|males|females|girls|boys|infants|respondents|'
          r'donors|twins|smokers|survivors|probands|clinicians|psychiatrists|neurosurgeons|physicians|soldiers)')
CONTROLS = (r'(?:(?:(?:age|sex|gender|education|IQ)[- ]*(?:,|and|/)?[- ]*)*(?:matched[- ]*)?'
            r'(?:(?:healthy|unaffected|non-?clinical|typically developing|neurotypical|normal|good sleep|non-?psychiatric|'
            r'matched|demographically matched|community|never-depressed)[ -]+)*'
            r'(?:controls?\b(?: (?:subjects|participants|individuals|children|adults|volunteers))?|'
            r'comparison (?:subjects|participants)|HCs?\b)|'
            r'(?:[\w-]+ ){0,3}?healthy (?:[\w-]+ ){0,2}?(?:volunteers|participants|subjects|individuals|adults|children|'
            r'adolescents|people|comparisons|peers|men|women|males|females))')

# ====================================================================== 2. Text tools

_SAME_LENGTH = {}
for _code in (0x2010, 0x2011, 0x2012, 0x2013, 0x2014, 0x2015, 0x2212, 0xFE63, 0xFF0D):
    _SAME_LENGTH[_code] = '-'
for _code in (0x00A0, 0x1680, 0x2000, 0x2001, 0x2002, 0x2003, 0x2004, 0x2005, 0x2006, 0x2007, 0x2008, 0x2009,
              0x200A, 0x202F, 0x205F, 0x3000):
    _SAME_LENGTH[_code] = ' '
_SAME_LENGTH.update({0x2018: "'", 0x2019: "'", 0x201C: '"', 0x201D: '"'})
_MIDDLE_DOT = re.compile('(?<=\\d)\u00b7(?=\\d)')
_TAGS = re.compile(r'</?(?:i|b|u|sub|sup|em|strong|jats:[A-Za-z0-9-]+)(?:\s[^<>]*)?/?>')


def plain(text):
    """The same text, character for character, with odd dashes, spaces and quotation marks made
    ordinary and the middle dot between digits (5\u00b75) made a decimal point. Nothing moves, so
    a place found in the plain text is the same place in the original."""
    return _MIDDLE_DOT.sub('.', text.translate(_SAME_LENGTH))


def _clean_title(title):
    text = _TAGS.sub('', html.unescape(str(title or '')))
    return plain(re.sub(r'\s+', ' ', text)).strip()


_UNITS = ['zero', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten', 'eleven', 'twelve',
          'thirteen', 'fourteen', 'fifteen', 'sixteen', 'seventeen', 'eighteen', 'nineteen']
_TENS = {'twenty': 20, 'thirty': 30, 'forty': 40, 'fourty': 40, 'fifty': 50, 'sixty': 60, 'seventy': 70,
         'eighty': 80, 'ninety': 90}
_NUMBER_WORD = '(?:%s)' % '|'.join(_UNITS[1:] + list(_TENS) + ['hundred', 'thousand'])
NUMBER_WORDS = r'%s(?:(?:[ -]| and )%s)*' % (_NUMBER_WORD, _NUMBER_WORD)
COUNT = r'(?:\d{1,3}(?:,\d{3})+|\d+|' + NUMBER_WORDS + r')'


def to_number(text):
    """'47', '1,271', 'Forty-seven' or 'one hundred and twenty' as an integer; None if it is none of these."""
    text = text.strip().lower().replace(',', '')
    if text.isdigit():
        return int(text)
    total, current, seen = 0, 0, False
    for word in re.split(r'[ -]+', text):
        if word == 'and':
            continue
        if word in _UNITS:
            current += _UNITS.index(word)
        elif word in _TENS:
            current += _TENS[word]
        elif word == 'hundred':
            current = max(current, 1) * 100
        elif word == 'thousand':
            total += max(current, 1) * 1000
            current = 0
        else:
            return None
        seen = True
    return total + current if seen else None


def _show_number(number):
    return '{:,}'.format(number)


# Words after which a full stop does not end a sentence.
_NOT_THE_END = set(['vs', 'eg', 'ie', 'al', 'fig', 'figs', 'approx', 'ca', 'cf', 'resp', 'dr', 'prof', 'st', 'inc',
                    'ltd', 'viz', 'eq', 'eqs', 'ref', 'refs', 'suppl', 'vol', 'nos', 'no', 'jr', 'mr', 'mrs', 'mt',
                    'incl', 'esp', 'ed', 'eds', 'sp', 'spp', 'var', 'ver', 'ext', 'dept', 'univ'])
_OPENERS = '([{'
_CLOSERS = ')]}'


def _starts_a_sentence(text, at):
    """True if the text at this place looks like the first word of a sentence."""
    if at >= len(text):
        return True
    char = text[at]
    if char in '"\'([' and at + 1 < len(text):
        char = text[at + 1]
    if char.isupper() or char.isdigit():
        return True
    if '\u03b1' <= char <= '\u03c9' or char in '\u00b5\u0394\u2206':          # a Greek letter: "\u03b1-synuclein was ..."
        return True
    # A technical word that begins in lower case: rTMS, tDCS, iTBS, mPFC, fMRI, p11, c-Fos.
    word = re.match(r'[a-z]{1,3}-?[A-Z0-9][A-Za-z0-9-]*', text[at:])
    return bool(word)


def split_sentences(text):
    """The sentences of a text as (start, end) pairs. The text must already be plain().

    A full stop ends a sentence only when white space and a sentence opening follow, and it is
    not inside brackets, not part of a number (p = .03, 5.5) and not an abbreviation (vs., e.g.,
    et al., Fig.)."""
    spans = []
    start = 0
    depth = 0
    length = len(text)
    i = 0
    while i < length:
        char = text[i]
        if char in _OPENERS:
            depth += 1
        elif char in _CLOSERS:
            depth = max(0, depth - 1)
        elif char in '.!?':
            end = i + 1
            while end < length and text[end] in '"\')]':          # closing marks belong to the sentence
                end += 1
            if end >= length:
                break
            if text[end] != ' ':
                i += 1
                continue
            after = end
            while after < length and text[after] == ' ':
                after += 1
            closed = text[i + 1:end].count(')') + text[i + 1:end].count(']')
            inside = depth - closed > 0
            if inside:
                # Inside brackets: carry on, unless the bracket never closes (a list "1) ... 2) ...").
                rest = text[end:end + 300]
                if not re.search(r'[)\]]', rest):
                    inside = False
            if not inside and _starts_a_sentence(text, after) and not _abbreviation_before(text, i, char):
                spans.append((start, end))
                start = after
                depth = 0
                i = after
                continue
        i += 1
    if start < length:
        spans.append((start, length))
    out = []
    for a, b in spans:
        while a < b and text[a] == ' ':
            a += 1
        while b > a and text[b - 1] == ' ':
            b -= 1
        if b > a:
            out.append((a, b))
    return out


def _abbreviation_before(text, at, char):
    if char != '.':
        return False
    word = re.search(r'([A-Za-z][A-Za-z.]*)$', text[max(0, at - 12):at])
    if not word:
        return False
    word = word.group(1)
    if '.' in word and len(word) <= 6:                       # e.g, i.e, U.S, i.v, a.m
        return True
    if len(word) > 1 and word.isupper() and word != 'NO':    # "the ALIC/VS. The ...", "in ED. A ...": a short name, not "vs." or "ed."
        return False
    if word.lower() in _NOT_THE_END:
        if word.lower() == 'no':                             # "No. 5" but not "... said no. The"
            return bool(re.match(r'\s*\d', text[at + 1:at + 4]))
        return True
    if len(word) == 1 and word.isupper():
        # An initial ("J. Smith") when another initial or a title stands before it.
        before = text[max(0, at - 6):at - 1]
        return bool(re.search(r'(?:^|[\s(])[A-Z]\.\s?$', before))
    return False


# ---------------------------------------------------------------- the abstract in parts

_OTHER_LABEL = re.compile(r'REGISTRATION|FUNDING|ETHICS|SUPPLEMENT|DIVERSITY|PLAIN LANGUAGE|LAY SUMMARY|HIGHLIGHT|'
                          r'KEY ?WORDS|IDENTIFIER|TRIAL NUMBER|LIMITATION|SIGNIFICANCE STATEMENT|IMPACT STATEMENT|'
                          r'LEVEL OF EVIDENCE|DATA AVAILABILITY|DISCLOSURE|CONFLICT|ABBREVIATION|VIDEO|GRAPHICAL|'
                          r'EXPERT OPINION|RECENT FINDINGS|AREAS COVERED|PROSPERO|PREREGISTRATION|ACKNOWLEDG')
_CONCLUSION_LABEL = re.compile(r'CONCLUSION|INTERPRETATION|SIGNIFICANCE|IMPLICATION|RELEVANCE|DISCUSSION|SUMMARY|MEANING')
_RESULT_LABEL = re.compile(r'RESULT|FINDING|OUTCOMES?$|OBSERVATION')
_METHOD_LABEL = re.compile(r'METHOD|DESIGN|SETTING|PARTICIPANT|PATIENT|SUBJECT|INTERVENTION|MEASURE|PROCEDURE|APPROACH|'
                           r'DATA SOURCE|STUDY SELECTION|DATA EXTRACTION|ELIGIBILITY|SEARCH|EXPOSURE|MATERIAL|ANALYSIS|'
                           r'SAMPLE|SELECTION CRITERIA|COLLECTION|RESEARCH STRATEGY')
_BACKGROUND_LABEL = re.compile(r'BACKGROUND|INTRODUCTION|OBJECTIVE|AIM|PURPOSE|IMPORTANCE|RATIONALE|CONTEXT|HYPOTHES|'
                               r'QUESTION|GOAL|MOTIVATION|SCOPE')


def role_of(label):
    """What a labelled part of an abstract holds: background, methods, results, conclusion, case
    (the story of one patient), other (never quoted) or '' (no label)."""
    label = label.upper()
    if not label:
        return ''
    if _OTHER_LABEL.search(label):
        return 'other'
    if _RESULT_LABEL.search(label) and 'MEASURE' not in label:
        return 'results'
    if _CONCLUSION_LABEL.search(label):
        return 'conclusion'
    if 'CASE' in label:
        return 'case'
    if _METHOD_LABEL.search(label):
        return 'methods'
    if _BACKGROUND_LABEL.search(label):
        return 'background'
    return 'other'


_INLINE_NAMES = (
    r'Background|Introduction|Objectives?|Aims?|Purpose|Rationale|Context|Importance|Hypothes[ie]s|Methods?|'
    r'Materials? and Methods|Methodology|Design|Study Design|Setting|Participants|Patients and Methods|'
    r'Subjects and Methods|Approach|Main Results|Results?|Findings|Key Findings|Outcomes|Conclusions?|Discussion|'
    r'Interpretation|Significance|Implications|Summary|Limitations|Trial Registration|Clinical Trial Registration|'
    r'Registration|Funding|Conclusions? and Relevance|Results and Discussion|Results and Conclusions?|'
    r'Discussion and Conclusions?|Case Presentation|Case Report|Case Description|Case|Aims and Objectives|'
    r'Background and Objectives?|Background and Aims?|Background/Objectives?|Background/Aims?|'
    r'Main Outcome Measures?|Measurements|Interventions?|Data Sources|Study Selection|Data Extraction|'
    r'Clinical Implications|Keywords')
# A label inside the text: "Methods: ..." or "METHODS: ...", at the start or after a full stop.
_KNOWN_INLINE = re.compile(r'(?:^|(?<=[.!?] )|(?<=[.!?])|(?<=[.!?]\)))((?:%s|%s))\s?: (?=["(\[]?[A-Z0-9])'
                           % (_INLINE_NAMES, _INLINE_NAMES.upper()))
_COPYRIGHT_TAIL = re.compile(r'\s*(?:\u00a9|\(c\) ?(?:19|20)\d\d|Copyright (?:\u00a9|\(c\)|(?:19|20)\d\d)).*$', re.I | re.S)


class _Part(object):
    """One part of the abstract: its label, what the label means, and its sentences."""

    def __init__(self, label, raw, offset=0, length=None):
        self.label = label
        self.role = role_of(label)
        self.raw = raw                                    # the whole original section text
        self.offset = offset                              # where this part starts in raw
        end = len(raw) if length is None else offset + length
        self.text = plain(raw[offset:end])                # plain copy, same positions (minus offset)
        tail = _COPYRIGHT_TAIL.search(self.text)
        if tail and tail.start() > 0:
            self.text = self.text[:tail.start()]
        self.sentences = split_sentences(self.text)

    def sentence(self, index):
        a, b = self.sentences[index]
        return self.text[a:b]

    def original(self, index):
        a, b = self.sentences[index]
        return self.raw[self.offset + a:self.offset + b]


def _parts(abstract):
    """The abstract as a list of parts. An abstract in one piece that carries its own labels
    ("Methods: ... Results: ...") is cut at them."""
    if isinstance(abstract, str):
        abstract = [{'label': '', 'text': abstract}]
    parts = []
    for item in abstract or []:
        if isinstance(item, str):
            label, raw = '', item
        elif isinstance(item, dict):
            label, raw = str(item.get('label') or ''), str(item.get('text') or '')
        else:
            continue
        if not raw.strip():
            continue
        label = label.strip().upper()
        if label == 'UNLABELLED':
            label = ''
        cuts = [] if label else list(_KNOWN_INLINE.finditer(plain(raw)))
        if len(cuts) < 2:
            again = _KNOWN_INLINE.match(plain(raw)) if label else None
            if again:
                parts.append(_Part(label, raw, again.end()))      # "RESULTS: Results: ..." keeps one label
            else:
                parts.append(_Part(label, raw))
            continue
        if cuts[0].start() > 0:
            parts.append(_Part('', raw, 0, cuts[0].start()))
        for number, cut in enumerate(cuts):
            end = cuts[number + 1].start() if number + 1 < len(cuts) else len(raw)
            parts.append(_Part(cut.group(1).upper(), raw, cut.end(), end - cut.end()))
    return parts


class _Doc(object):
    """Everything the rules read, prepared once."""

    def __init__(self, paper):
        self.title = _clean_title(paper.get('title'))
        self.pubtypes = set(str(p).lower() for p in (paper.get('pubtypes') or []))
        raw = paper.get('abstract')
        self.marked_up = False
        if isinstance(raw, str) and _TAGS.search(raw):
            self.marked_up = True                         # tags inside: read it, quote only what is untouched
            self.raw_abstract = raw
            raw = re.sub(r'\s+', ' ', _TAGS.sub(' ', html.unescape(raw))).strip()
        self.parts = _parts(raw)
        self.abstract = ' '.join(part.text for part in self.parts)
        self.whole = self.title + '. ' + self.abstract
        self.has_abstract = len(self.abstract.strip()) > 0
        self.labelled = any(part.label for part in self.parts)
        self._found = {}

    def sentences(self, roles=None):
        """Every sentence as (part, index, text), in reading order; roles limits the parts."""
        out = []
        for part in self.parts:
            if roles is not None and part.role not in roles:
                continue
            for index in range(len(part.sentences)):
                out.append((part, index, part.sentence(index)))
        return out


# Words that show a sentence is about other people's work, or about work still to be done.
_NOT_THIS_STUDY = re.compile(
    r'\b(?:previous(?:ly)?|prior|earlier|existing|published|several|many|most|few|future|further|larger|upcoming|'
    r'subsequent|warrant\w*|needed|necessary|required|should|recommend\w*|literature|studies|trials|'
    r'meta-analys[ei]s|have (?:shown|demonstrated|reported|suggested|found|been)|has (?:shown|demonstrated|been)|'
    r'(?:is|are) (?:now |currently |already )?(?:being )?(?:initiated|planned|underway|ongoing|started|launched)|'
    r'to date|so far|evidence from|data from other|established|pivotal|landmark)\b', re.I)


def _own_sentences(doc, pattern, flags=re.I):
    """Sentences of the abstract that match the pattern and are about this study itself."""
    out = []
    for part, index, text in doc.sentences():
        if part.role == 'other':
            continue
        found = re.search(pattern, text, flags)
        if found and not _NOT_THIS_STUDY.search(text):
            out.append((part, index, text, found))
    return out


def _says(doc, pattern, flags=re.I):
    """True if the title says it, or a sentence about this study itself says it."""
    if re.search(pattern, doc.title, flags):
        return True
    return bool(_own_sentences(doc, pattern, flags))


# ---------------------------------------------------------------- finding names from the word lists

def _compiled(entries):
    out = []
    for entry in entries:
        label, full = entry[0], entry[1]
        short = entry[2] if len(entry) > 2 else []
        out.append((label, re.compile(r'(?<![A-Za-z0-9-])(?:%s)' % full, re.I), short))
    return out


_INTERVENTIONS = _compiled(INTERVENTIONS)
_TARGETS = _compiled(TARGETS)
_SIGNALS = _compiled(SIGNALS)
_TASKS = _compiled(TASKS)
_DEFINED = re.compile(r'\(([A-Za-z][A-Za-z0-9/-]{1,11})\)')


def _short_ok(doc, short, full):
    """May this abbreviation be believed in this paper? Yes if the paper writes the full name, and
    never if the paper itself spells the abbreviation out as something else."""
    key = (short, full.pattern)
    if key in doc._found:
        return doc._found[key]
    answer = short in SAFE_SHORT or bool(full.search(doc.whole))
    for defined in _DEFINED.finditer(doc.whole):
        if defined.group(1) != short:
            continue
        before = doc.whole[max(0, defined.start() - 90):defined.start()]
        if full.search(before):
            answer = True
            break
        answer = False                                    # spelled out as something else
    doc._found[key] = answer
    return answer


def _mentions(doc, compiled, text):
    """Every place in text where an entry of a word list is named: [(start, end, label)], longest
    name first where two overlap."""
    found = []
    for label, full, shorts in compiled:
        for match in full.finditer(text):
            found.append((match.start(), match.end(), label))
        for short in shorts:
            if short not in text:
                continue
            if not _short_ok(doc, short, full):
                continue
            for match in re.finditer(r'(?<![A-Za-z0-9/-])%s(?![A-Za-z0-9])' % re.escape(short), text):
                found.append((match.start(), match.end(), label))
    found.sort(key=lambda item: (item[0], -(item[1] - item[0])))
    kept = []
    for item in found:
        if kept and item[0] < kept[-1][1]:
            continue                                      # inside a longer name already kept
        kept.append(item)
    return kept


def _drop_looser(labels, narrower):
    return [label for label in labels if not any(other in labels for other in narrower.get(label, []))]


# ====================================================================== 3. Design

_PROTOCOL_TITLE = re.compile(
    r'\b(?:study|trial|research|review|meta-analysis|analysis) protocol\b|\bprotocol (?:for|of) (?:a|an|the)\b|'
    r':\s*(?:a |an |the )?(?:(?:study|trial|research|review|clinical|pilot|feasibility|randomi[sz]ed|multicent(?:er|re)|controlled)\s+){0,3}protocol\b|\bprotocol paper\b|\brationale and design\b|\bdesign and rationale\b|'
    r'\bstudy design and (?:rationale|protocol|methods)\b|\bthe protocol of\b|\b(?:methods and design|design and methods) of (?:a|an|the)\b|'
    r'(?:[- ]controlled|[- ]blind(?:ed)?|randomi[sz]ed|\btrial|\bstudy),? protocol\.?$', re.I)
_FUTURE = re.compile(r'\b(?:participants|patients|subjects|individuals|volunteers|we|data|outcomes?|recruitment|'
                     r'the (?:study|trial|intervention|primary (?:outcome|endpoint)))\s+will\b', re.I)
_A_PLAN = re.compile(r'\bthis (?:[\w-]+ ){0,2}protocol (?:collects|will|aims|describes|outlines)\b|\bin this protocol will\b', re.I)
_REVIEW_TITLE = re.compile(r'\b(?:reviews?|overview|state[- ]of[- ]the[- ]art|primer|update on)\b', re.I)
_NOT_A_REVIEW_TITLE = re.compile(r'\b(?:chart|record|case|peer|retrospective|institutional|ethics) review\b|'
                                 r'\breview of (?:medical |clinical |patient )?(?:records|charts|cases)\b', re.I)
_REVIEW_SAYS = re.compile(
    r'\b(?:this|the present|the current|our|in this|in the present) (?:[\w-]+ ){0,2}review\b|'
    r'\b(?:this|the present) (?:article|paper|chapter|manuscript|work) (?:reviews|summari[sz]es|provides an overview|'
    r'discusses|outlines)\b|\b(?:here,? )?we (?:briefly |critically |systematically |first )?review\b|'
    r'\b(?:is|are) reviewed\b|\bwe (?:provide|present|offer|give) (?:an?|a (?:[\w-]+ ){0,2})(?:overview|review|synthesis|update)\b|'
    r'\bnarrative review\b|\bliterature review\b|\breview (?:aims|summari[sz]es|discusses|highlights|examines|explores|'
    r'provides|synthesi[sz]es|focuses|covers|outlines|describes|addresses)\b', re.I)
_VIEWPOINT_TITLE = re.compile(r'^(?:perspectives?|viewpoints?|opinion|commentary|comment|editorial|debate|essay|'
                              r'point of view|invited (?:commentary|perspective)|reflections?)\b\s*[:.-]|'
                              r':\s*(?:a |an )?(?:[\w-]+ )?(?:perspective|viewpoint|commentary|opinion|essay|position paper)\.?$', re.I)
_VIEWPOINT_SAYS = re.compile(
    r'\b(?:this|the present|in this|our) (?:[\w-]+ )?(?:perspective|viewpoint|commentary|opinion(?: piece| article| paper)?|'
    r'essay|editorial|position paper|hypothesis paper|theoretical (?:paper|article)|conceptual (?:paper|article))\b|'
    r'\bis a (?:narrative )?viewpoint\b', re.I)
_METHODS_TITLE = re.compile(
    r'\b(?:toolbox|toolkit|open-source|software|technical note|how I do it|technical report|technical description)\b|'
    r'(?:^|[:.?] )an? (?:[\w-]+,? ){0,5}?(?:method|technique|tool|algorithm|pipeline|platform|device|workflow|procedure) (?:for|to)\b',
    re.I)
_METHODS_SAYS = re.compile(
    r'\b(?:we|this (?:paper|article|work|study)|here,? we|the authors) (?:present|presents|introduce|introduces|describe|'
    r'describes|developed|develop|develops|propose|proposes|report|designed|built|created|implemented) (?:an?|the) '
    r'(?:[\w-]+,? ){0,6}(?:method|toolbox|toolkit|pipeline|tool|algorithm|platform|workflow|technique|software|package|'
    r'device|procedure|system|network)\b|'
    r'\ban? (?:novel|new) (?:[\w-]+,? ){0,5}(?:method|pipeline|toolbox|algorithm|technique|workflow|platform|network|device)'
    r'\b[^.;]{0,120}\b(?:is|was|are|were) (?:introduced|proposed|presented|developed|described)\b|'
    r'\b(?:is|was) (?:proposed|introduced|presented|developed)\b[^.;]{0,160}\bthe proposed (?:method|model|approach|'
    r'framework|algorithm|network|system|pipeline)\b', re.I | re.S)
_FINDING_TITLE = re.compile(r'\b(?:reveals?|shows?|predicts?|impairs?|induces?|reduces?|increases?|decreases?|improves?|enhances?|'
                            r'modulates?|identif(?:y|ies)|drives?|mediates?|regulates?|produces?|alters?|demonstrates?|uncovers?|'
                            r'links?|restores?|prevents?|underl(?:ie|ies)|(?:is|are) associated)\b', re.I)
_DATA_CUE = re.compile(
    r'\b(?:were|was) (?:recruited|enrolled|randomi[sz]ed|implanted|scanned|recorded)\b|'
    r'\bwe (?:recruited|enrolled|recorded|randomi[sz]ed|scanned|collected|applied|tested|analy[sz]ed|found|show)\b|'
    r'\b[pP] ?[<=] ?0?\.\d|\(n ?= ?\d', re.I)

_ONE_PATIENT_TITLE = re.compile(
    r'\bcase report\b(?!s)|\ba case (?:of|study|with|report)\b|\bsingle[- ](?:case|patient|subject)\b|\bn[- ]of[- ]1\b|'
    r'\bN ?= ?1\b|\b(?:a|one) patient\b|\bin an? (?:\d+[- ]year[- ]old |young |adult |adolescent |elderly )?'
    r'(?:patient|woman|man|girl|boy)\b|\bin an? (?:child|adolescent) with\b|\bfirst[- ]in[- ]human case\b', re.I)
_SEVERAL_PATIENTS = re.compile(r'\bcase series\b|\bcase reports\b|\b(?:two|three|four|five|six|seven|eight|nine|ten|\d+) '
                               r'(?:[\w-]+ )?(?:cases|patients)\b|\breport of (?:two|three|four|five|\d+)\b', re.I)
_SEVERAL_SAID = re.compile(r'\b(?:we|this) (?:report|present|describe)s? (?:on )?(?:a series of |a case series of )?'
                           r'(?:two|three|four|five|six|seven|eight|nine|ten|[2-9]|\d\d+) (?:[\w-]+ ){0,3}?(?:cases|patients|children|adults|youth)\b|'
                           r'\b(?:two|three|four|five|six|seven|eight|nine|ten|[2-9]|\d\d+) (?:[\w-]+ ){0,2}?(?:cases|patients) '
                           r'(?:are|were|is) (?:reported|presented|described)\b|\b(?:this|our|the present) case series\b|'
                           r'\bcase 1\b[^.]*\.[^.]*\bcase 2\b|\bpatient 1\b', re.I)
_AGE = (r'(?:an? |one |the )?\d{1,3}[- ]year[- ]old (?:[\w-]+ ){0,2}?(?:woman|man|girl|boy|male|female|patient|gentleman|lady|'
        r'child|adolescent|veteran)')
_ONE_PATIENT_SAYS = re.compile(
    r'\b(?:in|of|on) ' + _AGE + r'\b|\b' + _AGE + r'\b[^.;]{0,80}\b(?:presented|was (?:referred|admitted|implanted|treated)|'
    r'underwent|received|with a)\b|'
    r'\b(?:an?|one) (?:woman|man|girl|boy|male|female|patient) in (?:her|his|their) (?:early |mid-?|late )?'
    r'(?:teens|twenties|thirties|forties|fifties|sixties|seventies|eighties|\d0s)\b|'
    r'\bwe (?:report|present|describe) (?:the case of |a case of |the first case|a patient|a single patient|a woman|a man|'
    r'an? \d+[- ]year)|\bin this case report\b|\bthis case report\b|\ba single patient\b|\bthe patient\'s\b', re.I)

_RANDOM_TITLE = re.compile(r'(?<!non-)(?<!non)(?<!quasi-)(?<!not )\brandomi[sz]ed\b|\bRCT\b')
_RANDOM_NOT = re.compile(r'\bnon-?randomi[sz]ed\b|\bnot randomi[sz]ed\b|\bwithout randomi[sz]ation\b|\bquasi-?randomi[sz]ed\b', re.I)
_RANDOM_SAYS = re.compile(
    r'\b(?:were|was|been|being|then)\s+(?:\w+ly\s+)?(?:block[- ]|cluster[- ])?(?<!non-)randomi[sz]ed\b(?! order| sequence)|'
    r'\brandomly\s+(?:assigned|allocated|divided into|distributed)\b|\bwe\s+randomi[sz]ed\b|'
    r'^(?:in\s+)?(?:this|the present|the current|our)\s+(?:[\w-]+,?\s+(?:and\s+)?){0,9}?(?<!non-)(?<!non)(?<!quasi-)randomi[sz]ed\b(?! order| sequence)|'
    r'^in an?\s+(?:[\w-]+,?\s+(?:and\s+)?){0,9}?(?<!non-)(?<!non)(?<!quasi-)randomi[sz]ed\b(?! order| sequence)|'
    r'\bwe (?:conducted|performed|report|present|carried out|undertook|ran) (?:a|an|the)\s+(?:[\w-]+,?\s+(?:and\s+)?){0,9}?'
    r'(?<!non-)(?<!non)(?<!quasi-)randomi[sz]ed\b|'
    r'\b(?:study|trial) (?:was|is) (?:a |an )?(?:[\w-]+,?\s+(?:and\s+)?){0,9}?(?<!non-)(?<!non)(?<!quasi-)randomi[sz]ed\b|'
    r'\ban?\s+(?:[\w-]+,?\s+){0,9}?(?<!non-)(?<!non)randomi[sz]ed\b[^.;]{0,80}\b(?:was|were) (?:conducted|performed|carried out|undertaken)\b', re.I)
_RANDOM_OF_THINGS = re.compile(r'\b(?:order|orders|sequence|conditions?|trials|stimuli|blocks?|sessions?|sides?|sites|'
                               r'frequenc\w+|parameters?|settings?|pairs|electrodes?|contacts?)\b[^.;]{0,25}$', re.I)
_SHAM = re.compile(
    r'\bsham[- ]controlled\b|\b(?:active|real|verum|true|genuine)\b[^.;]{0,60}?\b(?:or|vs\.?|versus|and|than|compared (?:with|to))\s+'
    r'(?:a\s+)?sham\b|\bsham\b[^.;]{0,30}\b(?:or|vs\.?|versus|and)\s+(?:active|real|verum)\b|'
    r'\bsham (?:stimulation|group|arm|condition|coil|treatment|control|tDCS|rTMS|TMS|iTBS|cTBS|tACS|ECT|DBS|surgery|'
    r'procedure|intervention|neurofeedback|sessions?)\b', re.I)
_NO_SUCH_CONTROL = (r'\b(?:no|without|lack(?:ed|ing|s)?|absence of|did not (?:include|have|use|employ)|not include)\s+(?:of )?(?:an? |any )?'
                    r'%s[- ](?:control\w*|group|arm|condition|comparator|comparison)')
_PLACEBO = re.compile(r'\bplacebo[- ]controlled\b|\b(?:or|vs\.?|versus|and|with|to|than)\s+(?:matching\s+|matched\s+|a\s+|'
                      r'saline\s+|inactive\s+)?placebo\b', re.I)
_DOUBLE_BLIND = re.compile(r'\b(?:double|triple)[- ]blind(?:ed)?\b|\bdouble[- ]masked\b', re.I)
_CROSSOVER = re.compile(r'\bcross-?over\b', re.I)
_BLIND_CROSSOVER = re.compile(r'\b((?:double[- ]|single[- ]|triple[- ])?blind(?:ed)?|sham[- ]controlled|placebo[- ]controlled),?\s+'
                              r'(?:[\w-]+,?\s+){0,3}?cross-?over\b(?:\s+(?:trial|phase|study|period|design))?(?:\s*\(n ?= ?(\d+)\))?', re.I)
_OPEN_LABEL = re.compile(r'\bopen[- ]label\b|\bsingle[- ]arm\b|\buncontrolled (?:study|trial|pilot)\b', re.I)
_SECONDARY = re.compile(
    r'\b(?:secondary|post[- ]?hoc|exploratory|ancillary|pooled|follow-up|planned|retrospective|re-?)[- ]?analys[ei]s (?:of|from|using)\b'
    r'[^.;]{0,120}?\b(randomi[sz]ed|RCT|trial)', re.I)
_RETROSPECTIVE = re.compile(
    r'\bretrospective (?:[\w-]+,? ){0,4}?(?:study|analysis|analyses|review|report|cohort|series|chart|case|design|data|evaluation|'
    r'investigation|observational|comparison)\b|\b(?:we|were|was) retrospectively\b|\bretrospectively (?:reviewed|analy[sz]ed|'
    r'identified|evaluated|examined|collected|studied|assessed|included|compared|enrolled|investigated)\b', re.I)
_SERIES_CONTEXT = re.compile(r'\b(?:underwent|treated|implanted|operated|surgery|surgical|consecutive|resection|ablation|'
                             r'capsulotomy|stimulation|ECT|rTMS|TMS|DBS)\b', re.I)
_TWO_GROUPS = re.compile(r'\bcontrol group\b|\bcontrols\b(?! for)|\bcomparison group\b|\bcohort study\b|\bcase[- ]control\b|'
                         r'\b(?:two|three|both) groups\b', re.I)
_CONSECUTIVE = re.compile(r'\bconsecutive (?:[\w-]+ ){0,3}(?:patients|cases|subjects|participants|adults|children)\b', re.I)
_OTHER_DESIGNS = [
    ('Mendelian randomisation', r'\bmendelian randomi[sz]ation\b'),
    ('Genome-wide association study', r'\bgenome-wide association (?:study|studies|analysis|analyses|meta-analysis)\b'),
    ('Case series', r'\b(?:this|a|our|the present) (?:[\w-]+ )?case series\b|^[^.]*\bcase series\b'),
    ('Case-control', r'\bcase[- ]control (?:study|design|analysis)\b'),
    ('Cross-sectional', r'(?<!longitudinal and )\bcross-sectional (?:[\w-]+ ){0,2}(?:study|survey|analysis|design|investigation)\b|'
                        r'\b(?:this|in this) (?:[\w-]+ )?cross-sectional\b'),
    ('Qualitative study', r'\bqualitative (?:study|analysis|interviews?|research|design)\b|\bsemi-?structured interviews\b|'
                          r'\bthematic analysis\b|\bfocus groups\b'),
    ('Survey', r'\b(?:an?|this|our) (?:[\w-]+ ){0,3}survey (?:was|among|study)\b|\bwe (?:conducted|performed|distributed|'
               r'administered|carried out) (?:an?|the) (?:[\w-]+ ){0,3}survey\b|^[^.]*\bsurvey\b[^.]*$'),
    ('Prospective study', r'\b(?:this|a|an|our|in this|in a) (?:[\w-]+,? ){0,3}prospective(?:,? [\w-]+){0,3} '
                          r'(?:study|cohort|trial|investigation|analysis|series)\b|\bwe prospectively\b|\bwere prospectively\b'),
]


_STUDY_KINDS = (r'(?P<kind>randomi[sz]ed(?:,? (?:double-blind|sham-controlled|placebo-controlled))*(?: controlled| clinical)? trials|RCTs|'
                r'(?:[\w-]+ )?studies|(?:[\w-]+ )?trials|articles|publications|papers|reports|datasets)')
_STUDY_ADJECTIVES = r'(?:eligible |independent |unique |published |original |relevant |controlled |primary )*'
_STUDIES_IN = [
    # "Twenty-four randomized controlled trials (44 effect sizes; 1271 participants) met the inclusion criteria."
    re.compile(r'(?P<n>' + COUNT + r') ' + _STUDY_ADJECTIVES + _STUDY_KINDS +
               r'\b[^.;\d]{0,90}?(?:\bwere (?:finally |ultimately )?included|\bmet (?:the |our |all )?(?:inclusion|eligibility|selection)\b|'
               r'\bwere (?:eligible|retained|selected for inclusion)|\b(?:are|were) (?:included|synthesi[sz]ed|pooled|meta-analy[sz]ed)|'
               r'\bcomprising|\binvolving|\bencompassing|\bwith a total|\btotall?ing|\((?:n|N) ?=|\((?:\d+ effect|[\d,]+ (?:participants|patients)))', re.I),
    # "This review included 23 RCTs involving 1,713 participants."
    re.compile(r'\b(?:included|includes|including|pooled|synthesi[sz]ed|comprised|encompassed|meta-analy[sz]ed|a total of|'
               r'data from|results? from|across) (?:a total of )?(?P<n>' + COUNT + r') ' + _STUDY_ADJECTIVES + _STUDY_KINDS +
               r'\b(?=[^.;\d]{0,60}(?:\bwere (?:included|pooled|analy[sz]ed|eligible)|\bmet\b|\binvolving|\bcomprising|\bwith\b|\(|\.$|$))', re.I),
]
_ANY_STUDY_COUNT = re.compile(r'(?<![\w.,/=<>-])(?P<n>' + COUNT + r') ' + _STUDY_ADJECTIVES + _STUDY_KINDS + r'\b', re.I)


def _study_count(doc):
    """How many studies a review pooled, and of what kind: ('24 randomised trials', sentence) or None.
    Only a count the abstract says was included. Anything less clear gives nothing: a second
    count beside it, "of which 14 were pooled", or the number of records screened."""
    found = []
    for part, index, text in doc.sentences():
        if part.role in ('background', 'other'):
            continue
        if re.search(r'\bof (?:which|these|them)\b|\bscreened\b|\bidentified\b|\bretrieved\b|\byielded\b', text, re.I):
            continue
        for pattern in _STUDIES_IN:
            for match in pattern.finditer(text):
                number = to_number(match.group('n'))
                if number is None or number < 2 or number > 2000:
                    continue
                before = text[max(0, match.start('n') - 14):match.start('n')]
                if re.search(r'\b(?:of|from|among)(?: the)? $', before, re.I) and \
                        not re.search(r'\b(?:total of|data from|results? from) $', before, re.I):
                    continue
                if re.match(r'\s+and\s+' + COUNT + r'\b', text[match.end('kind'):], re.I):
                    return None                           # "12 RCTs and 14 case studies"
                kind = match.group('kind').lower()
                if 'random' in kind or kind == 'rcts':
                    name = 'randomised trials'
                elif kind.endswith('trials'):
                    name = 'trials'
                else:
                    name = 'studies'
                found.append((number, name, text, match.start('n')))
    if len(set(item[0] for item in found)) != 1:
        return None
    number, name, text, place = found[0]
    stop = text.find(':', place)
    beside = set(to_number(m.group('n')) for m in _ANY_STUDY_COUNT.finditer(text[:stop if stop > 0 else len(text)]))
    if len(beside - set([None])) > 1:
        return None                                       # two kinds of study counted side by side
    if any(item[1] == 'randomised trials' for item in found):
        name = 'randomised trials'
    return ('%s %s' % (_show_number(number), name), text)


_ANIMALS_USED = re.compile(
    r'\b(?:male|female|adult|adolescent|aged|young|juvenile|neonatal|wild-?type|transgenic|knock-?out|mutant|naive|'
    r'anesthetized|anaesthetized|awake|freely moving|head-fixed|C57BL/6J?|Sprague[- ]Dawley|Wistar|Long[- ]Evans|rhesus)\s+'
    r'(?:[\w/-]+\s+){0,3}?(?:rats?|mice|mouse|monkeys?|macaques?|zebrafish|marmosets?|pigs?|sheep)\b|'
    r'\b(?:rats|mice|monkeys|macaques|animals|zebrafish|marmosets|pigs|sheep|flies)\s+(?:were|was|received|underwent|exhibited|'
    r'showed|displayed|exposed|treated|injected|trained|performed|learned|had|with|that|lacking|expressing)\b|'
    r'\bin (?:rats|mice|monkeys|macaques|zebrafish|rodents|drosophila)\b|\b(?:mouse|rat|rodent|primate|animal) model of\b', re.I)


_IN_A_DISH = re.compile(r'\borganotypic\b|\bexplants?\b|\bcell cultures?\b|\bslice cultures?\b|\bcultured (?:neurons|cells|'
                        r'slices|astrocytes|microglia)\b|\bprimary (?:neurons|cultures?|cells)\b|\borganoids?\b|\bcell lines?\b(?!-)', re.I)


_A_LIVING_ANIMAL = re.compile(r'\bbehaviou?r\w*|\bin vivo\b|\bfreely moving\b|\bana?esthetized\b|\btrained\b|\bself-administ\w+|'
                              r'\binjected\b|\badministered\b|\bexposed\b|\bexposure\b|\bstress\w*|\bseeking\b|\bdrinking\b|\bintake\b|'
                              r'\bmodel of\b|\bknock-?out\b|\bdeficient\b|\btreated\b', re.I)


def _animals(doc):
    """The animals a study used ('rats', 'rats and mice') or '' if it is not clearly an animal study.
    The title must name the animal, or the abstract must say more than once that animals were used.
    Work on cultured tissue is not called an animal study, whatever animal the tissue came from."""
    in_title = [name for name, pattern in ANIMALS if re.search(pattern, doc.title, re.I)]
    if _IN_A_DISH.search(doc.title) or re.search(r'\bin vitro\b|\bex vivo\b', doc.title, re.I) or \
            (_IN_A_DISH.search(doc.abstract) and not in_title):
        return ''
    if re.search(r'\bslices\b', doc.whole, re.I) and not _A_LIVING_ANIMAL.search(doc.whole):
        return ''                                         # recordings from brain slices and nothing done to an animal
    counts = {}
    for name, pattern in ANIMALS:
        counts[name] = len(re.findall(pattern, doc.abstract, re.I))
    people = len(re.findall(r'\b(?:patients|participants|volunteers|healthy (?:controls|subjects|adults|individuals)|'
                            r'individuals with|people with|clinical trial|men and women)\b', doc.whole, re.I))
    used = len(_ANIMALS_USED.findall(doc.abstract))
    named = [name for name in counts if counts[name] >= 2 or name in in_title]
    if not named:
        return ''
    if in_title:
        if people > 1 or re.search(r'\bhumans?\b', doc.title, re.I):
            return ''
    elif used < 2 or people > 0:
        return ''
    if 'rodents' in named and len(named) > 1:
        named.remove('rodents')
    order = [name for name, _ in ANIMALS if name in named]
    if len(order) > 2:
        return ''
    return ' and '.join(order)


def _randomised(doc):
    """True if the paper says in its own words that it randomised people. PubMed's label alone is
    not enough, and a trial that others ran, or that is only planned, never counts."""
    if _RANDOM_NOT.search(doc.whole):
        return False
    if _RANDOM_TITLE.search(doc.title) and not re.search(r'\btrials\b|\bprotocol\b', doc.title, re.I):
        return True
    for part, index, text, found in _own_sentences(doc, _RANDOM_SAYS.pattern):
        before = text[:found.start()]
        if _RANDOM_OF_THINGS.search(before) and not re.search(r'\b(?:patients|participants|subjects)\b', before, re.I):
            continue                                      # the order of conditions was randomised, not the people
        return True
    if 'randomized controlled trial' in doc.pubtypes:
        loose = re.sub(r'mendelian randomi[sz]ation', '', doc.whole, flags=re.I)
        loose = re.sub(r'\b(?:from|of|in|within|nested within|during) (?:a|an|the|our|two|three|previous|prior) '
                       r'(?:[\w-]+,? ){0,6}randomi[sz]ed', '', loose, flags=re.I)
        return bool(re.search(r'\brandom(?:i[sz]ed|ly|i[sz]ation)\b', loose, re.I))
    return False


def _design(doc):
    """The design slot and the kind of paper: (text or '', kind).

    kind decides what else may be shown: 'none' (no abstract), 'notice', 'protocol', 'guideline',
    'meta', 'systematic', 'review', 'viewpoint', 'framework', 'methods', 'letter', 'case',
    'series', 'animal', 'trial', 'study' (an original study of another design) or '' (unknown)."""
    types = doc.pubtypes
    title = doc.title

    def has(*names):
        return any(name in types for name in names)

    # No abstract: only what PubMed's own label says.
    if not doc.has_abstract:
        if has('published erratum') or re.match(r'(?:erratum|corrigendum|correction)\b', title, re.I):
            return 'Correction notice', 'none'
        if has('retraction of publication'):
            return 'Retraction notice', 'none'
        if has('letter'):
            return 'Letter, no abstract', 'none'
        if has('editorial'):
            return 'Editorial, no abstract', 'none'
        if has('comment'):
            return 'Comment, no abstract', 'none'
        if has('news'):
            return 'News, no abstract', 'none'
        return '', 'none'
    if has('published erratum'):
        return 'Correction notice', 'notice'
    if has('retraction of publication'):
        return 'Retraction notice', 'notice'

    # Protocols: a plan, with no results and no participants yet.
    future = len(_FUTURE.findall(doc.abstract))
    still_to_come = len(re.findall(r'\bwill\b', doc.abstract, re.I))        # whatever stands before it: "the control condition will ..."
    if has('clinical trial protocol') or _PROTOCOL_TITLE.search(title) or future >= 3 or still_to_come >= 4 or \
            _A_PLAN.search(doc.abstract) or \
            any(re.search(r'ETHICS AND DISSEMINATION|METHODS AND ANALYSIS', part.label) for part in doc.parts):
        if re.search(r'systematic review|meta-analysis|scoping review', title, re.I):
            return 'Review protocol', 'protocol'
        return 'Study protocol', 'protocol'

    if has('practice guideline', 'guideline') or (
            re.search(r'\bguidelines? (?:for|on)\b|\b(?:clinical practice|practice|treatment|evidence-based) guidelines?\b', title, re.I)
            and not re.search(r'\b(?:adherence|according|concordan\w+|compliance|implement\w+|awareness|knowledge|following|'
                              r'care and use)\b', title, re.I)):
        return 'Guideline', 'guideline'
    if has('consensus statement', 'consensus development conference') or \
            re.search(r'\bconsensus (?:statement|recommendations?|guidelines?|paper|report)\b|\bexpert consensus\b|'
                      r'\bdelphi (?:study|consensus|survey|process)\b|\bposition (?:statement|paper)\b', title, re.I):
        return 'Consensus statement', 'guideline'

    # One described patient, when the title or PubMed's label says it is a case report.
    case_type = has('case reports')
    if case_type or _ONE_PATIENT_TITLE.search(title):
        if _SEVERAL_PATIENTS.search(title):
            return 'Case series', 'series'
        if _ONE_PATIENT_TITLE.search(title):
            return 'Single case', 'case'                  # the title says one patient
        if _SEVERAL_SAID.search(doc.abstract):
            return 'Case series', 'series'
        if _ONE_PATIENT_SAYS.search(doc.abstract) or \
                any(part.label in ('CASE PRESENTATION', 'CASE REPORT', 'CASE DESCRIPTION', 'CASE', 'CASE SUMMARY') for part in doc.parts):
            return 'Single case', 'case'
        return 'Case report', 'case'

    # Reviews of every kind. A bibliometric analysis counts papers and reviews none of them.
    if re.search(r'\b(?:bibliometric|scientometric)\w*\b', title, re.I) or \
            _own_sentences(doc, r'\b(?:bibliometric|scientometric) (?:analysis|study|review|approach)\b'):
        return 'Bibliometric analysis', 'review'
    if re.search(r'\bumbrella review\b|\breview of (?:systematic )?reviews\b|\bmeta-review\b', title, re.I):
        return 'Umbrella review', 'review'
    meta_title = re.search(r'\bmeta-?analy(?:sis|ses|tic)\b|\bmega-?analysis\b', title, re.I)
    meta_says = _own_sentences(doc, r'\b(?:we|this (?:study|paper|article|work)|the present study|here,? we|the authors) '
                                    r'(?:conducted|performed|carried out|undertook|present|report|did) (?:an?|the) '
                                    r'[\w\s,-]{0,60}?meta-analy|\b(?:this|the present|our|in this) (?:[\w-]+ ){0,4}meta-analysis\b')
    if has('meta-analysis') or meta_title or meta_says:
        if re.search(r'genome-wide association|\bGWAS\b', doc.whole):
            return 'Genome-wide association meta-analysis', 'study'
        name = 'Network meta-analysis' if re.search(r'\bnetwork meta-?analy', doc.whole, re.I) else 'Meta-analysis'
        count = _study_count(doc)
        return (name + ', ' + count[0] if count else name), 'meta'
    if has('systematic review') or re.search(r'\bsystematic (?:literature )?review\b|\bsystematic(?:ally)? search', title, re.I):
        count = _study_count(doc)
        return ('Systematic review, ' + count[0] if count else 'Systematic review'), 'systematic'
    if has('scoping review') or re.search(r'\bscoping review\b', title, re.I):
        return 'Scoping review', 'review'
    if has('editorial') or re.match(r'editorial\b', title, re.I):
        return 'Editorial', 'viewpoint'
    if _VIEWPOINT_SAYS.search(doc.abstract) or _VIEWPOINT_TITLE.search(title):
        return 'Viewpoint', 'viewpoint'
    says_review = any(not re.search(r'\b(?:chart|records?|retrospective|case|peer|medical)\b', found.group(0), re.I)
                      for found in _REVIEW_SAYS.finditer(doc.abstract))
    if has('review') or (_REVIEW_TITLE.search(title) and not _NOT_A_REVIEW_TITLE.search(title)) or says_review:
        return 'Review', 'review'
    if has('comment'):
        return 'Commentary', 'viewpoint'
    if has('letter'):
        return 'Letter', 'letter'

    # A framework: the title calls it one and the abstract reports no data of its own.
    if re.search(r'\b(?:framework|theory|taxonomy|roadmap|road map)\b', title, re.I) and not _DATA_CUE.search(doc.abstract) and \
            not any(part.role == 'results' for part in doc.parts) and not _FINDING_TITLE.search(title):
        return 'Framework', 'framework'
    # A methods paper presents a method. A title that states a finding, or a randomised trial, is not one.
    randomised = _randomised(doc)
    if any(part.label in ('NEW METHOD', 'NEW METHODS', 'COMPARISON WITH EXISTING METHODS', 'COMPARISON WITH EXISTING METHOD')
           for part in doc.parts) or ((_METHODS_SAYS.search(doc.abstract) or _METHODS_TITLE.search(title))
                                      and not randomised and not _FINDING_TITLE.search(title)):
        return 'Methods paper', 'methods'

    # One patient described in the abstract, with no group beside them.
    if _ONE_PATIENT_SAYS.search(doc.abstract) and not _SEVERAL_PATIENTS.search(doc.abstract) and \
            not re.search(r'\b(?:adverse|died|death|suicide|complication)', (_ONE_PATIENT_SAYS.search(doc.abstract).group(0)), re.I):
        if _participants(doc, 'study') is None:
            return 'Single case', 'case'

    animals = _animals(doc)
    if animals:
        return 'Animal study: ' + animals, 'animal'
    if re.search(r'\b(?:rats?|mice|mouse|rodents?|monkeys?|macaques?|zebrafish)\b', doc.whole, re.I) and \
            not re.search(r'\b(?:patients|participants|volunteers)\b', doc.whole, re.I):
        return '', 'animal'                               # animals somewhere, people nowhere: no human design

    secondary = _SECONDARY.search(title) or _own_sentences(doc, _SECONDARY.pattern)
    if secondary:
        match = secondary if hasattr(secondary, 'group') else secondary[0][3]
        if re.match(r'randomi|RCT', match.group(1), re.I) or re.search(r'randomi[sz]ed|\bRCT\b', doc.whole, re.I):
            return 'Secondary analysis of a randomised trial', 'study'
        return 'Secondary analysis of a trial', 'study'

    # Trials.
    if randomised:
        words = ['Randomised']
        no_sham = re.search(_NO_SUCH_CONTROL % 'sham', doc.whole, re.I)
        no_placebo = re.search(_NO_SUCH_CONTROL % 'placebo', doc.whole, re.I)
        if _says(doc, _SHAM.pattern) and not no_sham:
            words.append('sham-controlled')
        elif _says(doc, _PLACEBO.pattern) and not no_placebo and not no_sham:
            words.append('placebo-controlled')
        elif _says(doc, _DOUBLE_BLIND.pattern):
            words.append('double-blind')
        elif _says(doc, r'\bopen[- ]label\b') and not _says(doc, r'\bblind'):
            words.append('open label')
        if _says(doc, _CROSSOVER.pattern):
            words.append('crossover')
        return ', '.join(words), 'trial'

    crossover = _BLIND_CROSSOVER.search(title)
    if not crossover:
        own = _own_sentences(doc, _BLIND_CROSSOVER.pattern)
        crossover = own[0][3] if own else None
    if crossover:
        word = crossover.group(1).lower()
        if word.startswith('sham'):
            return 'Sham-controlled crossover', 'trial'
        if word.startswith('placebo'):
            return 'Placebo-controlled crossover', 'trial'
        return 'Blinded crossover', 'trial'
    sham_controlled = _says(doc, r'\bsham[- ]controlled\b') and not re.search(_NO_SUCH_CONTROL % 'sham', doc.whole, re.I)
    open_label = _says(doc, _OPEN_LABEL.pattern)
    retrospective = _says(doc, _RETROSPECTIVE.pattern)
    if sham_controlled and (open_label or retrospective) and not re.search(r'\bsham[- ]controlled\b', title, re.I):
        return '', 'trial'              # the abstract says both, so which one this study is stays unsaid
    if sham_controlled:
        return 'Sham-controlled', 'trial'
    if retrospective:
        # Looking back at records is never an open-label trial, and a study that sets two groups
        # against each other is not a series.
        if re.search(r'\b(?:patients|cases)\b', doc.whole, re.I) and _SERIES_CONTEXT.search(doc.whole) and \
                not _TWO_GROUPS.search(doc.whole) and not _COMPARES_IN_THE_TITLE.search(title):
            return 'Retrospective series', 'series'
        return 'Retrospective study', 'study'
    if open_label:
        return 'Open label', 'trial'
    if _CONSECUTIVE.search(doc.whole):
        return 'Consecutive series', 'series'
    for name, pattern in _OTHER_DESIGNS:
        if _says(doc, pattern):
            return name, 'study'
    if has('observational study'):
        return 'Observational study', 'study'
    return '', ''


# ====================================================================== 4. Participants

_COUNT_PEOPLE = re.compile(
    r'(?<![\w.,/=<>-])(?P<n>' + COUNT + r')(?![\w%]|[.,]\d| ?%)\s+(?P<adj>(?:[A-Za-z][\w\'/-]*\s+){0,6}?)(?P<noun>' + PEOPLE + r')\b', re.I)
_COUNT_CONTROLS = re.compile(
    r'(?<![\w.,/=<>-])(?P<n>' + COUNT + r')(?![\w%]|[.,]\d| ?%)\s+(?P<noun>' + CONTROLS + r')\b', re.I)
_NOT_AN_ADJECTIVE = re.compile(
    r'\b(?:of|in|from|to|and|or|with|the|a|an|for|at|on|by|were|was|who|that|which|per|than|as|is|are|had|have|has|'
    r'between|among|after|before|during|weeks?|months?|years?|days?|hours?|minutes?|sessions?|mg|hz|ma|min|studies|trials|'
    r'sites|cent(?:er|re)s|hospitals|countries|items?|points?|times|more|fewer|additional|other|further|different|'
    r'separate|percent|controls?|healthy)\b', re.I)
_OWN_TOTAL = re.compile(
    r'\b(?:enrolled|included|recruited|randomi[sz]ed|randomly|studied|underwent|received|(?:were|was) treated|treated with|'
    r'participated|took part|(?:were|was) implanted|implanted with|analy[sz]ed|(?:were|was) (?:assessed|evaluated|examined|'
    r'scanned|tested|interviewed|followed|operated|assigned|allocated|investigated)|comprised|consisted|sample of|cohort of|'
    r'series of|total of|data (?:from|of|on|for)|receiving|who received|recordings? (?:from|in)|recorded (?:from|in)|we (?:report|describe|present|studied|'
    r'examined|investigated|evaluated|assessed|tested|compared|recorded|scanned)|participants were|conducted (?:in|among|on|with)|'
    r'performed (?:in|on)|study (?:of|in|with|involving)|trial (?:of|in|with|involving)|involving|outcomes (?:in|of))\b', re.I)
_NOT_THE_TOTAL = re.compile(
    r'\b(?:previous(?:ly)?|prior|earlier|published|literature|worldwide|globally|annually|each year|per year|million|estimated|'
    r'affects?|to date|have been|has been|meta-analys\w+|systematic review|studies|reports|reference|normative|connectome|atlas|'
    r'template|independent|replication|validation|training|test set|held-out|external|publicly available|screened|'
    r'assessed for eligibility|approached|invited|referred|excluded|withdrew|dropped out|drop-?outs?|lost to follow-up|'
    r'discontinued|declined|ineligible|will|planned|plan to|target sample|sample size|power (?:analysis|calculation)|to be|'
    r'subset|subgroup|subsample|of whom|of these|of them|among them|a further|another|remaining|twice|'
    r'in the (?:[\w-]+ ){1,2}(?:group|arm|condition)|as (?:a |the )?(?:control|comparison) group|served as|'
    r'as controls|(?:experiment|study|cohort|sample|dataset) (?:\d|one|two|three|I{1,3}|[AB])\b|'
    r'completed (?:both|all)|returned)\b', re.I)
_SUBSET_BEFORE = re.compile(r'(?:\d|%|\b' + _NUMBER_WORD + r')\s+(?:out )?of(?: the)?\s*$|\b(?:of the|among the|and|or|to|vs\.?|versus|than|only|'
                            r'least|over|nearly|approximately|about|around|almost|up to|more than|fewer than|less than|'
                            r'another|additional|further|remaining|other|each|every|per)\s*$|\d\s*,\s*$|[(/>\u2265<\u2264~]\s*$', re.I)
_JOINED_WORDS = r'(?:included|enrolled|analy[sz]ed|studied|recruited|treated|implanted|randomi[sz]ed|interviewed|surveyed)'
_OF_THOSE_IN = re.compile(
    r'^Of (?:the )?(?P<n>' + COUNT + r')\s+(?:(?P<before>' + _JOINED_WORDS + r')\s+)?(?:[\w-]+\s+){0,3}?(?P<noun>' + PEOPLE + r')'
    r'(?:\s+(?:who were |that were |who |that )?(?P<after>' + _JOINED_WORDS + r'))?\b', re.I)
_OF_THOSE_SCREENED = re.compile(
    r'^Of (?:the )?' + COUNT + r'\s+(?:[\w-]+\s+){0,4}?(?P<noun>' + PEOPLE + r')\s+(?:who were |that were )?'
    r'(?:screened|assessed|approached|referred|invited|identified|evaluated)\b[^.;]{0,80}?,\s*(?P<n>' + COUNT + r')\s+'
    r'(?:\([^)]*\)\s+)?(?:(?:[\w-]+\s+){0,3}?' + PEOPLE + r'\s+)?'
    r'(?:were (?:randomi[sz]ed|enrolled|included|implanted|treated)|underwent|received)', re.I)
_N_IN_BRACKETS = re.compile(r'\((?:total )?[nN] ?= ?(?P<n>\d{1,3}(?:,\d{3})+|\d+)\)')


def _clauses(text):
    """A sentence cut at the semicolons that stand outside brackets, as (start, clause) pairs."""
    out = []
    start = 0
    depth = 0
    for place, char in enumerate(text):
        if char in '([':
            depth += 1
        elif char in ')]':
            depth = max(0, depth - 1)
        elif char == ';' and depth == 0:
            out.append((start, text[start:place]))
            start = place + 1
    out.append((start, text[start:]))
    return out


def _count_in(text, strict=True):
    """The study's own number of participants as read from one sentence: (number, noun, controls or None).
    None when the sentence gives no such number or gives one that may be a part, a plan or another study."""
    # "Of the 90 patients evaluated, 42 ..." and "Of 30 participants screened, 20 underwent ...".
    flow = _OF_THOSE_IN.search(text)
    if flow and (flow.group('before') or flow.group('after')):
        number = to_number(flow.group('n'))
        if number and number >= 2 and not _NOT_THE_TOTAL.search(text[:flow.end()]):
            return number, flow.group('noun').lower(), None
    flow = _OF_THOSE_SCREENED.search(text)
    if flow:
        number = to_number(flow.group('n'))
        if re.search(r'\d[^.]{0,60}\b(?:were|was) (?:included|analy[sz]ed|eligible|evaluable)\b', text[flow.end():]):
            return None                                   # a third, smaller number follows: unclear
        if number and number >= 2:
            return number, flow.group('noun').lower(), None
        return None
    for offset, clause in _clauses(text):
        if strict and not _OWN_TOTAL.search(clause):
            continue
        if _NOT_THE_TOTAL.search(clause):
            continue
        everyone = []                                     # every count of people in the clause
        for match in _COUNT_PEOPLE.finditer(clause):
            if _NOT_AN_ADJECTIVE.search(match.group('adj')):
                continue
            number = to_number(match.group('n'))
            if number is None or number < 2:
                continue
            before = clause[:match.start()]
            a_part = bool(_SUBSET_BEFORE.search(before)) and not re.search(
                r'\b(?:total|sample|cohort|series|group|data|outcomes|study|consisted|comprised|composed) of\s*$', before, re.I)
            if re.match(r'\s*\(\s*\d+(?:\.\d+)?\s*%', clause[match.end():]):
                a_part = True                             # "27 patients (57.4%)": a part of the whole
            if before.count('(') > before.count(')') or re.match(r'\s+(?:each|per (?:group|arm|condition))\b', clause[match.end():]) \
                    or re.search(r'\bgroups? of\s*$', before, re.I):
                a_part = True                             # inside brackets, or the size of one group
            if re.match(r'\s*(?:of|among|from|out of)(?: the| all| these| those)?\s*$', before, re.I):
                a_part = True                             # "Of 213 patients, 81 received ...": the group the sample was drawn from
            noun = match.group('noun').lower()
            mixed = re.match(r'\s*(?:and|or|/)\s*(?:[A-Za-z-]+ )?(' + PEOPLE + r')\b', clause[match.end():], re.I)
            if mixed:                                     # "146 inpatients and outpatients" are not 146 inpatients
                both = set([noun, mixed.group(1).lower()])
                noun = 'patients' if both <= set(['inpatients', 'outpatients', 'patients']) else 'participants'
            everyone.append((match.start(), match.end(), number, noun, a_part))
        if not everyone:
            continue
        first = everyone[0]
        if first[4]:
            return None                                   # the first count is a part of something: unclear
        start, end, number, noun = first[:4]
        others = everyone[1:]
        controls = list(_COUNT_CONTROLS.finditer(clause))
        after = clause[end:]
        opened = re.match(r'\s*\(', after)
        if opened or re.match(r'[^,;:(]{0,60}:', after):
            # "197 participants: 66 ..., 67 ... and 64 controls" and "94 participants (61 patients and 33
            # controls)" name the whole first; the counts that follow are its parts.
            close = len(clause)
            if opened:
                depth = 0
                for place in range(end + opened.end() - 1, len(clause)):
                    if clause[place] == '(':
                        depth += 1
                    elif clause[place] == ')':
                        depth -= 1
                        if depth == 0:
                            close = place + 1
                            break
            if any(g[2] > number for g in others if g[0] < close):
                return None
            beside = [m for m in controls if m.start() >= close]
            if any(g[0] >= close for g in others) or len(beside) > 1:
                return None
            if beside:
                if _COUNT.search(clause[close:beside[0].start()]):
                    return None
                return number, noun, to_number(beside[0].group('n'))
            if re.search(r'\bcontrols?\b|\bhealthy\b', clause[close:], re.I):
                return None
            return number, noun, None
        if others:
            return None                                   # two groups side by side: which one is the whole?
        if len(controls) == 1 and controls[0].start() > end and not _COUNT.search(clause[end:controls[0].start()]):
            beside = to_number(controls[0].group('n'))
            if beside and beside >= 2:
                return number, noun, beside
        if controls or re.search(r'\bcontrols\b|\bhealthy\b|\bHCs?\b|\b(?:control|comparison) (?:subjects|participants|individuals)\b', clause):
            return None                                   # a control group is there but its size is unclear
        return number, noun, None
    return None


_COUNT = re.compile(r'(?<![\w.,/=<>-])' + COUNT + r'(?![\w%]|[.,]\d| ?%)\s', re.I)


def _participants(doc, kind):
    """The participants slot: '47 patients', '83 patients, 77 controls', or None."""
    if kind in ('meta', 'systematic'):
        count = _study_count(doc)
        if not count:
            return None
        found = re.findall(r'(?<![\w.,/=<>-])(\d{1,3}(?:,\d{3})+|\d+) (?:[\w-]+ ){0,2}?(participants|patients|subjects|individuals)\b', count[1])
        numbers = set(to_number(n) for n, _ in found)
        if len(numbers) != 1:
            return None
        text = '%s %s' % (_show_number(numbers.pop()), found[0][1].lower())
        controls = list(_COUNT_CONTROLS.finditer(count[1]))
        if len(controls) == 1:
            return text + ', %s controls' % _show_number(to_number(controls[0].group('n')))
        if controls or re.search(r'\bcontrols?\b|\bhealthy\b', count[1], re.I):
            return None
        return text
    if kind not in ('trial', 'series', 'study', ''):
        return None
    answer = None
    in_title = _count_in(doc.title, strict=False)
    if in_title:
        answer = in_title
    if answer is None:
        for part, index, text in doc.sentences():
            if part.role in ('other', 'conclusion'):
                continue
            if part.role == 'background' and not re.search(r'\b(?:underwent|(?:were|was) (?:enrolled|included|recruited|implanted|treated)|'
                                                           r'we (?:report|describe|present|studied))\b', text, re.I):
                continue
            answer = _count_in(text)
            if answer and index + 1 < len(part.sentences) and re.match(
                    r'(?:of (?:these|those|them|whom)|among (?:these|those|them))\b', part.sentence(index + 1), re.I):
                answer = None
                continue
            if answer:
                break
            lone = _N_IN_BRACKETS.findall(text)
            if len(lone) == 1 and part.role != 'background' and len(set(_N_IN_BRACKETS.findall(doc.abstract))) == 1:
                bracket = _N_IN_BRACKETS.search(text)
                before = text[:bracket.start()]
                words = before.split()[-6:]
                tail = ' '.join(words)
                noun = re.search(r'\b(' + PEOPLE + r')\b', tail, re.I)
                if noun and not _NOT_THE_TOTAL.search(text) and not re.search(
                        r'\b(?:group|arm|active|sham|placebo|controls?|responders|each|condition|stimulation|versus|vs)\b', tail, re.I):
                    number = to_number(bracket.group('n'))
                    if number and number >= 2:
                        answer = (number, noun.group(1).lower(), None)
                        break
    if not answer:
        return None
    number, noun, controls = answer
    if noun == 'cases':
        noun = 'patients' if re.search(r'\bpatients\b', doc.whole, re.I) else 'cases'
    text = '%s %s' % (_show_number(number), noun)
    if controls:
        text += ', %s controls' % _show_number(controls)
    return text


# ====================================================================== 5. Intervention or task

_JOINED = re.compile(r'\b(?:combined with|in combination with|in conjunction with|plus|paired with|alongside|augment\w+ (?:with|by|of)|'
                     r'added to|add-on to|adjunct(?:ive)? to|as an (?:adjunct|additional treatment|add-on) to|together with|'
                     r'concurrent with|coupled with|with concurrent|with)\b|^\s*\+\s*$|^\s*-\s*$', re.I)
_AFTER = re.compile(r'\b(?:after|following)\b', re.I)
_VERSUS = re.compile(r'\b(?:versus|vs\.?|compared (?:with|to)|or)\b', re.I)


_SEVERAL_PATTERNS = re.compile(r'\bcomposite\b|\bsequential\b|\bhybrid\b|\bprim(?:ed|ing)\b|\bcombin(?:ed|ing|ation of) (?:[\w-]+ ){0,3}?'
                               r'(?:protocols?|patterns?|paradigms?)\b', re.I)
_ANOTHER_PATTERN = re.compile(r'\b(?:low|high)[- ]frequency (?:r?TMS|stimulation|repetitive)\b|\b\d+[- ]?Hz (?:r?TMS|repetitive)\b', re.I)


def _intervention(doc, kind):
    """The intervention as the title names it (see FROM_THE_ABSTRACT for the two exceptions).
    Two interventions are joined as the title joins them; three or more give nothing."""
    in_title = _mentions(doc, _INTERVENTIONS, doc.title)
    labels = []
    for start, end, label in in_title:
        if label not in labels:
            labels.append(label)
    from_title = bool(labels)
    counts = {}                                           # in how many sentences of the abstract each one is named
    for part, index, text in doc.sentences():
        if part.role == 'other':
            continue
        for label in set(label for start, end, label in _mentions(doc, _INTERVENTIONS, text)):
            counts[label] = counts.get(label, 0) + 1
    if not labels:
        if kind in ('review', 'viewpoint', 'framework', 'guideline', 'meta', 'systematic', 'letter', 'none', 'notice'):
            return None
        labels = [label for label in counts if counts[label] >= 2 and label in FROM_THE_ABSTRACT]
        if len(labels) != 1:
            return None
    else:
        # A more exact name from the abstract replaces a loose one from the title (TMS -> rTMS).
        for position, label in enumerate(labels):
            need = 1 if label == 'electrical stimulation' else 2
            exact = [other for other in NARROWER.get(label, []) if counts.get(other, 0) >= need and other not in labels]
            if len(exact) == 1 and label in ('TMS', 'electrical stimulation', 'theta burst stimulation'):
                if _SEVERAL_PATTERNS.search(doc.whole) or ('TBS' in exact[0] and _ANOTHER_PATTERN.search(doc.whole)):
                    continue                              # iTBS plus low-frequency TMS is not "iTBS"
                labels[position] = exact[0]
        labels = _drop_looser(labels, NARROWER)
    plain_labels = labels
    labels = [_qualified(doc, label) for label in labels]
    if len(labels) == 1:
        partner = _partner(doc, plain_labels[0], counts) if from_title else None
        return labels[0] + (' with ' + partner if partner else '')
    if len(labels) == 2 and from_title:
        places = {}
        for start, end, label in in_title:
            places.setdefault(_qualified(doc, label), (start, end))
        ordered = sorted([item for item in places.items() if item[0] in labels], key=lambda item: item[1][0])
        if len(ordered) != 2:
            return None
        (first, (a1, b1)), (second, (a2, b2)) = ordered
        between = doc.title[b1:a2]
        if re.search(r'\bcombin\w+\s+(?:[\w-]+\s+){0,3}$', doc.title[:a1], re.I) and re.match(r'^\s*(?:\([^)]*\)\s*)?and\s', between, re.I):
            return '%s with %s' % (first, second)
        if re.match(r'^-?\s*primed\s*$', between, re.I):
            return '%s-primed %s' % (first, second)
        if _AFTER.search(between):
            return '%s after %s' % (first, second)
        if _VERSUS.search(between):
            return '%s vs %s' % (first, second)
        if _JOINED.search(between):
            return '%s with %s' % (first, second)
        return '%s and %s' % (first, second)
    return None


def _qualified(doc, label):
    """A few interventions carry a word that changes what was done."""
    if label == 'capsulotomy':
        if re.search(r'\b(?:gamma[- ]knife|gamma ventral|radiosurg\w+)\b', doc.whole, re.I):
            return 'gamma knife capsulotomy'
        if re.search(r'\blaser\b|\bLITT\b', doc.whole):
            return 'laser capsulotomy'
        if re.search(r'focused ultrasound', doc.whole, re.I):
            return 'focused ultrasound capsulotomy'
        if re.search(r'\b(?:radiofrequency|thermo)', doc.whole, re.I):
            return 'radiofrequency capsulotomy'
    if label == 'DBS':
        if re.search(r'(?:DBS|deep brain stimulation)(?: \(DBS\))? (?:programming|parameters?)\b', doc.whole, re.I) and \
                re.search(r'\b(?:programming|parameters?|optimi[sz]\w+|contact (?:selection|configuration))\b', doc.title, re.I):
            return 'DBS programming'
    if label in ('iTBS', 'rTMS', 'TMS') and re.search(r'\baccelerated\b', doc.title, re.I):
        return 'accelerated ' + label
    return label


def _partner(doc, label, counts):
    """A second intervention that the abstract says was combined with the first."""
    for part, index, text in doc.sentences():
        if part.role == 'other' or _NOT_THIS_STUDY.search(text):
            continue
        found = _mentions(doc, _INTERVENTIONS, text)
        mine = [item for item in found if item[2] == label or label in NARROWER.get(item[2], []) or item[2] in NARROWER.get(label, [])]
        others = [item for item in found if item not in mine and counts.get(item[2], 0) >= 2
                  and item[2] not in NEVER_A_PARTNER
                  and label not in NARROWER.get(item[2], []) and item[2] not in NARROWER.get(label, [])]
        if not mine or len(set(item[2] for item in others)) != 1:
            continue
        other = others[0]
        nearest = min(mine, key=lambda item: abs(item[0] - other[0]))
        a, b = (nearest[1], other[0]) if nearest[0] < other[0] else (other[1], nearest[0])
        between = text[a:b]
        if len(between) < 140 and re.search(r'\b(?:combined with|in combination with|in conjunction with|paired with|plus|'
                                             r'alongside|augment\w+|adjunct\w*|concurrent)\b', between, re.I):
            return other[2]
        if re.search(r'\bcombined\s*$', text[:min(nearest[0], other[0])], re.I) and re.match(r'^\s*(?:\([^)]*\)\s*)?and\s*$', between):
            return other[2]
    return None


def _task(doc, kind):
    """A named task, when the title names it or the abstract says people did it."""
    if kind in ('review', 'viewpoint', 'framework', 'guideline', 'meta', 'systematic', 'letter', 'none', 'notice', 'protocol'):
        return None
    in_title = [label for start, end, label in _mentions(doc, _TASKS, doc.title)]
    if in_title:
        return in_title[0]
    counts = {}
    for start, end, label in _mentions(doc, _TASKS, doc.abstract):
        counts[label] = counts.get(label, 0) + 1
    if 'gambling task' in counts and 'Iowa gambling task' in counts:
        del counts['gambling task']
    good = [label for label in counts if counts[label] >= 2]
    if len(good) == 1:
        return good[0]
    if len(counts) == 1:
        label = list(counts)[0]
        full = [full for name, full, shorts in _TASKS if name == label][0]
        if re.search(r'\b(?:performed|completed|performing|during|using|on|in|with) (?:an? |the )?(?:[\w-]+ ){0,3}?(?:%s)' % full.pattern,
                     doc.abstract, re.I):
            return label
    return None


# ====================================================================== 6. Target

_ANCHOR = (r'(?:stimulat\w+|DBS|rTMS|TMS|iTBS|cTBS|TBS|tDCS|tACS|ultrasound|lesions?|lesioning|ablat\w+|capsulotom\w+|'
           r'electrodes?|leads?|implant\w+|target\w*|microinject\w+|inject\w+|infus\w+|optogenetic\w*|chemogenetic\w*|'
           r'photostimulat\w+|photoinhibit\w+|record\w+|LFPs?|potentials)')
_LINK_WORDS = (r'(?:of|in|to|over|at|on|from|into|within|onto|targeting|targeted|applied|delivered|placed|implanted|located|'
               r'centered|centred|aimed|directed|bilaterally|bilateral|unilateral|left|right|the|a|an|both|human|rat|mouse|'
               r'dorsal|ventral|medial|lateral|chronic|acute|activation|inhibition|silencing|manipulation|stimulation|was|were|'
               r'\(DBS\)|\(rTMS\)|\(TMS\)|\(tDCS\)|\(iTBS\)|\(cTBS\))')
_LINK_BEFORE = re.compile(r'\b' + _ANCHOR + r'\b[\s,]*(?:' + _LINK_WORDS + r'[\s,]*){0,7}$', re.I)
_LINK_AFTER = re.compile(r'^(?:\s*\([A-Za-z/-]{2,12}\))?[- ]+(?:DBS|deep brain stimulat\w+|stimulat\w+|rTMS|TMS|iTBS|cTBS|tDCS|lesions?|'
                         r'ablat\w+|capsulotom\w+|leads?|electrodes?|recordings?|LFPs?|local field potentials?|implant\w+|targets?\b|'
                         r'neuromodulation)', re.I)
_AND_NEXT = re.compile(r'^(?:\s*\([^)]{1,24}\))?\s*(?:,|/|and|or|versus|vs\.?|-)?\s*(?:,|and|or)?\s*(?:the |left |right |bilateral |an? )*$', re.I)
_SLASH = re.compile(r'^(?:\s*\([A-Za-z]{2,8}\))?\s?/\s?(?:the )?$')


_PATHWAY_AFTER = re.compile(r'^\s?(?:-|\u2192|->)\s?(?!DBS|deep brain|stimulat|rTMS|TMS|iTBS|cTBS|tDCS|tACS|lesion|target|record|LFP|'
                            r'implant|ablat|electrode|lead|inject|specific|dependent|mediated|related|based|derived|guided)[A-Za-z]|'
                            r'^[- ](?:to|onto)[- ](?:the )?[\w-]+ (?:projections?|pathway|circuit|inputs?)|'
                            r'^[- ]?(?:projecting|projections?|pathway|inputs?|afferents?|efferents?|terminals)\b', re.I)
_PATHWAY_BEFORE = re.compile(r'[A-Za-z]\s?(?:-|\u2192|->)\s?$|\b(?:projections?|inputs?|pathway|afferents?) (?:from|to) (?:the )?$', re.I)
_OTHER_PLACE_AFTER = re.compile(r'^(?:\s*\([^)]{1,24}\))?\s*(?:,|/|or|and|versus|vs\.?)\s+(?:the )?'
                                r'(?:(?:left|right|bilateral) [A-Z][A-Za-z0-9]{1,6}\b|'
                                r'(?:left |right |bilateral )?(?:[a-z-]+ ){0,3}(?:cortex|gyrus|nucleus|lobule|lobe|junction)\b)')
_OTHER_PLACE_BEFORE = re.compile(r'(?:\b(?:left|right|bilateral) [A-Z][A-Za-z0-9]{1,6}|\b(?:cortex|gyrus|nucleus|lobule|lobe|junction))'
                                 r'(?:\s*\([^)]{1,24}\))?\s*(?:,|/|or|and|versus|vs\.?)\s+(?:the |left |right |bilateral |an? )*$')


def _linked_targets(doc, text):
    """Targets named in this text as the place stimulated, lesioned or recorded: (list in order, clear).
    A target counts when words such as "stimulation of the" stand before it or "DBS" follows it.
    clear is False when a place this file does not know stands beside one, so the list may be short."""
    found = _mentions(doc, _TARGETS, text)
    spans = [(start, end) for start, end, label in found]
    linked = []
    clear = True
    previous_end = None
    previous_linked = False
    previous_label = None
    for start, end, label in found:
        before = text[max(0, start - 70):start]
        after = text[end:end + 60]
        if label == previous_label and previous_end is not None and text[previous_end:start].strip() == '(':
            previous_end = end + 1 if text[end:end + 1] == ')' else end
            continue                                      # the same place again, as its abbreviation in brackets
        previous_label = label
        if _PATHWAY_AFTER.search(after) or _PATHWAY_BEFORE.search(before):
            previous_end, previous_linked = end, False     # one end of a pathway ("ACC-ZI"), not a target
            continue
        is_linked = bool(_LINK_BEFORE.search(before) or _LINK_AFTER.search(after))
        slash = False
        if not is_linked and previous_end is not None and previous_linked:
            gap = text[previous_end:start]
            if _SLASH.match(gap):
                is_linked, slash = True, True
            elif len(gap) < 40 and _AND_NEXT.match(gap):
                is_linked = True
        elif is_linked and previous_end is not None and previous_linked and _SLASH.match(text[previous_end:start]):
            slash = True
        if is_linked:
            if slash and linked:
                if label not in linked[-1].split('/'):
                    linked[-1] = linked[-1] + '/' + label
            elif label not in linked and not any(label in item.split('/') for item in linked):
                linked.append(label)
            # Is an unknown place joined to this one ("left DLPFC or left XYZ")?
            beside = _OTHER_PLACE_AFTER.match(after)
            if beside and not any(a < end + beside.end() and b > end + beside.start() + 1 for a, b in spans if a >= end):
                clear = False
            beside = _OTHER_PLACE_BEFORE.search(before)
            if beside:
                a_place = start - len(before) + beside.start()
                if not any(a < start and b > a_place for a, b in spans if a < start):
                    clear = False
        previous_end, previous_linked = end, is_linked
    return linked, clear


_INSIDE_THE_HEAD = set(['local field potentials', 'single-neuron recordings', 'stereo-EEG', 'intracranial EEG', 'subdural EEG',
                        'intracranial recordings', 'ECoG'])


def _target(doc, kind, intervention, signal):
    """The target slot: one or two places tied to the stimulation, the lesion or the recording.
    From the title when the title ties them; from the abstract only for a paper that has an
    intervention or a recording from inside the head, and only for a place named at least twice."""
    if kind in ('none', 'notice', 'protocol', 'guideline'):
        return None
    targets, clear = _linked_targets(doc, doc.title)
    if not clear:
        return None
    in_title = set(label for start, end, label in _mentions(doc, _TARGETS, doc.title))
    inside = signal and any(name in _INSIDE_THE_HEAD for name in signal.split(' and '))
    if not targets and kind not in ('review', 'viewpoint', 'framework', 'meta', 'systematic', 'letter') and (intervention or inside):
        counts = {}
        passing = set()                                   # tied in, but named only once in passing
        for start, end, label in _mentions(doc, _TARGETS, doc.whole):
            counts[label] = counts.get(label, 0) + 1
        for part, index, text in doc.sentences():
            if part.role == 'other' or _NOT_THIS_STUDY.search(text):
                continue
            if part.role == 'background' and index < len(part.sentences) - 1:
                continue
            linked, clear = _linked_targets(doc, text)
            if linked and not clear:
                return None
            for label in linked:
                if label in targets:
                    continue
                if part.role == 'methods' or all(counts.get(piece, 0) >= 2 for piece in label.split('/')):
                    targets.append(label)
                else:
                    passing.add(label)
        if targets and passing - set(targets):
            return None                                   # one of a list of targets is in doubt: show none of them
        named = set(piece for label in targets for piece in label.split('/'))
        if in_title and not in_title <= named:
            return None                                   # the title names a place the abstract did not tie in
    if not targets and intervention and 'capsulotomy' in intervention and 'after' not in intervention:
        return 'anterior limb of internal capsule'       # what a capsulotomy cuts, by definition
    if not targets or len(targets) > 2:
        return None
    return ' and '.join(targets)


# ====================================================================== 7. Signal

_RECORDED_BEFORE = re.compile(r'\b(?:record\w+|acquir\w+|underwent|undergo\w*|collected|measur\w+|using|used|via|during|'
                              r'simultaneous|concurrent|combined|resting-state|task-based|analy[sz]ed)\b[^.;]{0,40}$', re.I)
_RECORDED_AFTER = re.compile(r'^(?:\s*\([A-Za-z0-9/-]{1,12}\))?[^.;,(]{0,30}\b(?:record\w+|data|signals?|scans?|scanning|activity|power|'
                             r'oscillat\w+|connectivity|acquisition|measures?|study|analys[ie]s|experiments?|revealed|showed)\b', re.I)


# Data the study borrowed, not recorded: a normative connectome, an atlas, a biobank.
_BORROWED_DATA = re.compile(r'\b(?:normative|connectomes?|atlas(?:es)?|biobank|template|publicly available|open-access)\b', re.I)
_STARTS_WITH_THE_STUDY = re.compile(r'(?:this|the present|the current|in this|in the present|here|we|our)\b', re.I)


def _signal(doc, kind):
    """The recorded signal: named in the title, or named in the abstract as something this study
    recorded (words such as "recorded", "using" or "data" stand next to it)."""
    if kind in ('none', 'notice', 'protocol', 'guideline', 'letter'):
        return None
    labels = []
    for start, end, label in _mentions(doc, _SIGNALS, doc.title):
        if label not in labels:
            labels.append(label)
    if not labels and kind not in ('review', 'viewpoint', 'framework', 'meta', 'systematic'):
        counts = {}
        recorded = set()
        opened = doc.labelled
        for part, index, text in doc.sentences():
            if part.role == 'other':
                continue
            if not opened and (_STUDY_OPENING.search(text) or _STARTS_WITH_THE_STUDY.match(text)):
                opened = True                             # an abstract in one piece: the study starts here
            background = part.role == 'background' or not opened or bool(_NOT_THIS_STUDY.search(text)) or \
                bool(_BORROWED_DATA.search(text))
            for start, end, label in _mentions(doc, _SIGNALS, text):
                counts[label] = counts.get(label, 0) + 1
                if not background and (_RECORDED_BEFORE.search(text[:start]) or _RECORDED_AFTER.search(text[end:])):
                    recorded.add(label)
        labels = [label for label in counts if label in recorded]
        labels = _drop_looser(labels, NARROWER_SIGNAL)
        labels.sort(key=lambda label: -counts.get(label, 0))
        if len(labels) > 2:
            # Three or more: keep the two the abstract dwells on, if two clearly stand out.
            if counts.get(labels[1], 0) >= 2 and counts.get(labels[2], 0) <= 1:
                labels = labels[:2]
            else:
                return None
    labels = _drop_looser(labels, NARROWER_SIGNAL)
    if not labels or len(labels) > 2:
        return None
    return ' and '.join(labels)


# ====================================================================== 8. The sentence

_TEX = re.compile(r'\$|\\[A-Za-z]{2,}|\\[%&_{}()\[\]]|[_^]\{|\{\\|\\\\')
_BROKEN = re.compile(r'\( | \)|\[ | \]| [,;:](?: |$)|[=<>(,;:] ?- \d|</?[A-Za-z][^<>]{0,40}>|&(?:[a-z]+|#\d+|#x[0-9a-f]+);|'
                     r'\ufffd|[\u0000-\u0008\u200b-\u200f\u2028\u2029\ufeff]|\bp ?\? ?0|  |[a-z)]\.(?-i:[A-Z])[a-z]', re.I)
_NEVER_QUOTED = re.compile(r'https?://|www\.|\bNCT ?\d{6}|\bISRCTN|\bPROSPERO\b|\bCRD ?\d{6}|ClinicalTrials\.gov|\bregistered\b|'
                           r'\u00a9|\bcopyright\b|all rights reserved|\bfunded by\b|\bfunding\b|\bgrant\b', re.I)

_TIME_OR_DOSE = re.compile(
    r'(?<![\w.])\d+(?:\.\d+)?(?:\s?-\s?\d+(?:\.\d+)?)?[- ]?(?:weeks?|wks?|months?|mos?|years?|yrs?|days?|hours?|hrs?|h|minutes?|mins?|'
    r'seconds?|secs?|s|ms|sessions?|pulses|hz|khz|ma|mv|v|ua|\u00b5a|\u03bca|mg(?:/kg)?|kg|g|ml|mm|cm|nm|\u00b5m|\u03bcm|um|t|tesla|'
    r'items?|year-old|years? old|fold)\b|'
    r'\b(?:week|day|month|year|visit|session|phase|stage|grade|type|class|experiment|study|cohort|aim|figure|fig\.?|table|'
    r'area|layer|version|wave|time ?point|block|step|part|site|item|cluster|component|factor|model|sample|level|case|'
    r'group|arm|age[ds]?|lobule|postnatal day|embryonic day)s? \d+(?:\.\d+)?(?:\s?(?:-|to|and)\s?\d+)?\b|'
    r'\b(?:19|20)\d\d\b', re.I)
_CODE_WORD = re.compile(r'\b[A-Za-z\u03b1-\u03c9]+[-/]?\d+(?:/\d+)?[A-Za-z0-9-]*\b|\b\d+[-]?[A-Za-z\u03b1-\u03c9]{2,}[A-Za-z0-9-]*\b|\b\d+[A-Za-z]\b')
_NUMBER_WITH_PEOPLE = re.compile(r'\b' + NUMBER_WORDS + r'\s+(?:(?:out )?of\b|\(|(?:[\w-]+ ){0,2}' + PEOPLE + r'\b)', re.I)
_STATISTIC = re.compile(
    r'\b[pPq](?:corr|adj|FDR|FWE|fdr|fwe|-?values?| values?|-?corrected|-?adjusted)? ?[<>=\u2264\u2265] ?0?\.\d|\b(?:95|99|90) ?% ?(?:CI|CrI|confidence|credible)|'
    r'\bCI\b|\u03b7p?2 ?= ?0?\.\d|'
    r'\b(?:OR|HR|RR|IRR|SMD|MD|AUC|ICC|aOR|aHR)\b ?[=:(]? ?-?\d|\b(?:d|g|r|rs|t|F|z|b|B|R2|\u03b2|\u03b7|\u03c1|\u03c72)\s?(?:\([^)]{1,12}\))? ?= ?-?\d|'
    r'\bCohen\'?s d\b|\bHedges\'? g\b|\d ?%|\bn ?= ?\d|(?<![\w/.-])\d+ ?/ ?\d+(?= (?:[\w-]+ ){0,2}?(?:' + PEOPLE[3:-1] + r'|animals|mice|rats|eyes|sites|sessions|studies|trials|procedures|electrodes|contacts|leads|hemispheres)\b| \(\d|, ?\d+(?:\.\d+)? ?%)|\d(?:\.\d+)? ?(?:\u00b1|\+/-) ?\d|'
    r'\bfrom -?\d+(?:\.\d+)?%? (?:\S+ ){0,6}?to -?\d|\b\d+(?:\.\d+)? ?(?:vs\.?|versus) ?\d|\b\d+ of \d+\b|\bout of \d+', re.I)
_DIRECTION = re.compile(
    r'\b(?:improv\w+|reduc\w+|decreas\w+|increas\w+|declin\w+|worsen\w+|higher|lower|greater|larger|smaller|fewer|more|less|'
    r'faster|slower|longer|shorter|stronger|weaker|better|worse|superior|inferior|elevat\w+|enhanc\w+|attenuat\w+|suppress\w+|'
    r'diminish\w+|ameliorat\w+|alleviat\w+|exacerbat\w+|impair\w+|fell|rose|dropped|gain(?:ed|s)?|lost|associat\w+|correlat\w+|'
    r'predict\w+|respon(?:se|ded|ders?)|remission|remitted|relapsed?|significan\w+|differ\w+|outperform\w+|'
    r'(?:up|down)-?regulat\w+|potentiat\w+|inhibit\w+|facilitat\w+|accelerat\w+|delay\w+|prolong\w+|shorten\w+|normali[sz]\w+|'
    r'restor\w+|rescu\w+|abolish\w+|block\w+|prevent\w+|induc\w+|evok\w+|elicit\w+|modulat\w+|alter\w+|chang\w+|effect sizes?|'
    r'odds|hazard|accuracy|AUC|sensitivity|specificity|prevalence|incidence|explain\w+|account\w+ for|achiev\w+|reached|'
    r'efficac\w+|benefit\w*|favou?r\w*|abstinen\w+|identif\w+|reveal\w+|show\w+|yield\w+|heritab\w+|related to|'
    r'underperform\w+|positively|negatively|inversely|rates?|hyper-?\w{4,}|hypo-?\w{4,})\b', re.I)
_NULL = re.compile(
    r'\bnot (?:superior|inferior|significant\w*|statistically|associated|different|differ|improve|reduce|change|affect|alter|'
    r'predict|correlate\w*|related|observed|found|detected|show|yield|reach|sufficient|effective|better|more effective)\b|'
    r'\bno (?:statistically )?(?:significant|significantly|detectable|evidence|difference|differences|effect|effects|change|'
    r'changes|improvement|association|associations|correlation|interaction|benefit|intergroup|between-group|group|main|'
    r'overall|clear|reliable|robust|additional|added|meaningful|clinically)\b|\bdid not (?:\w+ )?(?:differ|improve|reduce|'
    r'change|affect|alter|reach|show|significantly|predict|correlate|yield|result|lead|produce|separate|outperform|detect)\b|'
    r'\b(?:were|was) not (?:\w+ )?(?:significant|superior|associated|different|observed|found|detected|related|affected|altered)\b|'
    r'\bnon-?significant\b|\bfailed to\b|\bneither\b|\bsimilar (?:between|across|in both|for both)\b|\bcomparable (?:between|across|in both)\b|'
    r'\bunchanged\b|\bno longer significant\b', re.I)
_FLOW = re.compile(
    r'\b(?:were|was) (?:enrolled|included|recruited|randomi[sz]ed|screened|allocated|assigned|identified|eligible|excluded|'
    r'analy[sz]ed|retrieved|reviewed|implanted)\b|\bmean age\b|\bmedian age\b|\bmean \(SD\) age\b|\byears old\b|\bwere (?:female|male|women|men)\b|'
    r'\b(?:follow-up|follow up) (?:was|of|duration|period|ranged)\b|\bcompleted the (?:study|trial|treatment|intervention|protocol|'
    r'follow-up|assessment)\b|\bdropped out\b|\bwithdrew\b|\blost to follow-up\b|\bbaseline characteristics\b|'
    r'\b(?:review|search|analysis|synthesis) (?:included|identified|yielded)\b|\bincluded \d+ (?:articles|studies|trials|papers)\b|'
    r'\bwe (?:included|identified|enrolled|recruited|studied) (?:a total of |a cohort of )?\d+\b|'
    r'\bstudies (?:had|were|used|focused|employed|included|varied|differed)\b|'
    r'\bdemographic\w*\b|\baverage age\b|\b% (?:male|female|women|men)\b|\bin our sample \(|'
    r'\b(?:hospitals|cent(?:er|re)s|clinicians|respondents|psychiatrists|physicians|neurosurgeons) responded\b|'
    r'\bmet (?:the |our |all )?(?:inclusion|eligibility) criteria\b|\b(?:studies|articles|records|papers|publications|trials|RCTs) '
    r'(?:were|was|met|with|involving|comprising|including|\()|\bsearch\b|\bdatabases?\b|'
    r'\b(?:did not differ|no (?:significant )?differences?|similar|comparable|balanced|matched)\b[^.;]{0,80}\bat baseline\b|'
    r'\bat baseline\b[^.;]{0,80}\b(?:did not differ|no (?:significant )?differences?|were similar|were comparable)\b|'
    r'\bat baseline,? (?:there|the groups|groups)\b|\bparticipated\b|\bconsented\b|\bresponse rate of the survey\b|'
    r'\bwere (?:similar|comparable|balanced|matched) (?:at baseline|in age|for age|on age)\b', re.I)
_SAFETY = re.compile(r'\badverse\b|\bside[- ]effects?\b|\bcomplications?\b|\btolerat\w+\b|\bsafe(?:ty)?\b|\bhemorrhage\b|\binfections?\b|'
                     r'\bdeaths?\b|\bseizures? occurred\b|\bserious\b', re.I)
_EFFICACY = re.compile(r'improv|reduc|decreas|respon|remission|remitted|symptom|scores?\b|efficac|abstinen|relaps', re.I)
_SAFETY_STUDY = re.compile(r'\bsafety\b|\bsafe\b|\btolerab\w+|\bfeasib\w+|\badverse\b|\bcomplications?\b|\bside[- ]effects?\b', re.I)
_QUALITY = re.compile(r'\b(?:risk of bias|methodological quality|certainty of (?:the )?evidence|publication bias|'
                      r'quality of (?:the )?(?:evidence|studies|included)|GRADE|PEDro|funnel plot|Egger)\b')
_POOLED_EFFECT = re.compile(r'\b(?:SMD|MD|OR|RR|HR)\b ?=? ?-?\d|\b[gd] ?= ?-?\d|effect sizes?|pooled|favou?r\w*|reduc\w+|improv\w+|'
                            r'decreas\w+|increas\w+', re.I)
_SECONDARY_FINDING = re.compile(r'\b(?:secondary|exploratory|post[- ]?hoc|subgroups?|sensitivity analys\w+|additional analys\w+)\b|'
                                r'^(?:[\w-]+ ){1,5}also\b|'
                                r'^(?:additionally|in addition|furthermore|moreover|also|similarly|likewise|finally|lastly|second|'
                                r'secondly|third|thirdly|interestingly|of note|further)\b', re.I)
# A sentence that cannot be read alone: it points back at the one before.
_NEEDS_THE_SENTENCE_BEFORE = re.compile(
    r'^(?:this|these|it|they|such|those|the latter|the former|in contrast|conversely|by contrast|but|and|whereas|while|also)\b|'
    r'\b(?:this|these) (?:treatment|effects?|manipulation|intervention|changes?|relationship|association|differences?|'
    r'patterns?|proportions?|neurons|cells|mice|rats|animals|patients|participants|groups?|regions?|alterations?|'
    r'findings|results|observations|data)\b|\bthe (?:two|three) (?:treatments|agents|drugs|interventions|methods|approaches)\b', re.I)
_NOT_A_FINDING = re.compile(
    r'\b(?:hypothesi[sz]\w*|we (?:expected|predicted|aimed|sought)|aim(?:ed|s)? to|sought to|to (?:determine|evaluate|assess|'
    r'investigate|examine|test|explore) whether|(?:was|were|is|are) defined (?:as|by)|defined as|(?:inclusion|exclusion|eligibility|diagnostic|entry) criteria|'
    r'(?:was|were) (?:assessed|measured|evaluated|quantified|estimated|calculated|computed|determined|collected|recorded|'
    r'acquired|obtained|administered|delivered|applied|performed|conducted|carried out) (?:using|with|by|via|at|on|before|'
    r'after|over|for|in|from|through)|we (?:used|performed|conducted|recruited|enrolled|collected|measured|applied|employed|'
    r'trained|acquired|administered|recorded|analy[sz]ed|assessed|examined|investigated|tested whether|compared)\b|'
    r'statistical significance was|significance (?:level|threshold) was|were considered (?:statistically )?significant|'
    r'power (?:analysis|calculation)|power to detect|will be|would be|remains? (?:unknown|unclear|to be)|is (?:unknown|unclear)|'
    r'(?:was|were) (?:induced|established|generated|injected|implanted|housed|exposed|subjected|trained|divided|given|'
    r'randomly|then|subsequently|explored|extracted|entered|modell?ed|fitted|computed|calculated|applied|used) |'
    r'completed (?:an?|the|two|three|\d+) |'
    r'little is known|has been (?:shown|reported|associated|linked|proposed|suggested)|have been (?:shown|reported|associated|'
    r'linked|proposed|suggested)|previous(?:ly)?|prior (?:studies|work|research))', re.I)
_PRIMARY_NAMED = re.compile(
    r'\bprimary (?:efficacy |clinical |safety )?(?:outcomes?|end ?points?|outcome measures?|measures?|aims?)\b'
    r'(?: measures?)?(?: of (?:this|the) (?:study|trial))? (?:was|were|is|are|included|comprised|:)\s*(?P<what>[^.;]{3,160})', re.I)
_PRIMARY_STOP = set('''the a an of in at on to and or for from with by as was were is are change changes score scores total
    baseline week weeks month months day days year years primary outcome outcomes endpoint measured assessed using scale
    rating mean difference between groups group after before post pre treatment end follow-up followup rate rates
    proportion number percentage defined reduction improvement response time point points version item items that this
    which their than least each per both all any during over'''.split())
_TITLE_STOP = set('''effect effects study studies trial trials patients patient disorder disorders disease treatment
    treatments between during after following versus among using based their these those with without within analysis
    clinical randomized randomised controlled double blind pilot human humans adult adults model models novel role
    evidence results review systematic association associated outcomes outcome'''.split())
_CONCLUSION_OPENING = re.compile(
    r'^(?:in conclusion|in summary|to conclude|in sum\b|overall|taken together|together|collectively|altogether|thus|therefore|'
    r'hence|we conclude|our (?:findings|results|data|study|work|observations|analys[ei]s)|these (?:findings|results|data|'
    r'observations)|this (?:study|work|finding|report|research|analysis|trial|paper)|the (?:present |current )?(?:findings|'
    r'results|data|study|evidence)|(?:current|available|existing) evidence|findings|results|conclusions?:?)\b', re.I)
_CONCLUSION_VERB = re.compile(
    r'\b(?:suggests?|indicates?|demonstrates?|shows?|supports?|highlights?|provides?|reveals?|establish\w*|implicates?|'
    r'underscores?|may|might|could|can|conclude|propose|offers?|represents?|identif\w+|advances?|extends?|informs?|'
    r'is (?:a |an )?(?:promising|feasible|safe|effective|associated)|are (?:promising|feasible|safe|effective|associated)|'
    r'appears?|seems?|points? to|lays?|opens?|paves?)\b', re.I)
_AIM_WORDS = re.compile(r'\b(?:aim(?:ed|s)?|sought|investigat(?:ed|es)|examin(?:ed|es)|evaluat(?:ed|es)|explor(?:ed|es)|'
                        r'assess(?:ed|es)|was designed|were designed|purpose|objective|describes|reports on|tested)\b', re.I)
_ONLY_A_WISH = re.compile(
    r'\b(?:further|future|additional|larger|more) (?:[\w-]+ ){0,4}?(?:research|studies|trials|work|investigations?|validation|'
    r'replication|data) (?:is|are|will be|should|may be|might be|remain|would be)\b|\b(?:is|are) (?:needed|warranted|required|'
    r'necessary)\b|\bwarrants? (?:further|future|additional|replication|confirmation|testing|investigation)|\blimitations?\b|'
    r'\bshould be interpreted\b|\bremains? to be\b|\bneeds? to be\b|\bcaution\b|\blimit(?:s|ed|ing)? the\b|'
    r'\bgenerali[sz]ab\w+', re.I)
# "Results showed that X was higher" reports a finding; it is not what the authors conclude.
_REPORTS_A_FINDING = re.compile(r'^(?:the )?(?:results|findings|analys[ei]s|data) (?:show|showed|shows|shown|revealed|reveal|'
                                r'reveals|were|was|are|is|from|of|for|in|on)\b', re.I)
_STUDY_OPENING = re.compile(
    r'\b(?:we|(?:this|the present|the current) (?:[\w-]+ ){0,2}(?:study|trial|paper|article|work|report|investigation)|here)\b[^.;]{0,60}?'
    r'\b(?:investigat\w+|examin\w+|test(?:ed|s)?|assess\w+|evaluat\w+|studied|used|recorded|performed|conducted|analy[sz]ed|'
    r'measured|compared|applied|developed|enrolled|recruited|report|show|found|demonstrate|identif\w+|aim\w*|sought|'
    r'hypothesi[sz]ed|explor\w+|characteri[sz]\w+|combin\w+|leverag\w+|present|describe)', re.I)
_FINDING_VERB = re.compile(
    r'\bwe (?:found|find|observed|observe|show|showed|demonstrate|demonstrated|report|identified|identify|detected|discovered)\b|'
    r'\b(?:results|analys[ei]s|data|findings) (?:show\w*|reveal\w*|indicate\w*|demonstrate\w*)\b|\b(?:revealed|showed|exhibited|'
    r'displayed|demonstrated|resulted in|led to|was associated|were associated|improved|reduced|decreased|increased|induced|'
    r'impaired|enhanced|abolished|prevented|predicted|correlated|did not|was not|were not|no significant)\b', re.I)


_OPENS_WITH_A_FINDING = re.compile(r'\bwe (?:found|find|show|showed|demonstrate|report that|identif\w+|observed)\b', re.I)


def _word_count(text):
    return len(text.split())


def _balanced(text):
    for opener, closer in ('()', '[]', '{}'):
        if text.count(opener) != text.count(closer):
            return False
    return text.count('"') % 2 == 0


def _quotable(text):
    """May this sentence be shown? Not if it is long, a fragment, or carries TeX or broken markup."""
    words = _word_count(text)
    if words > 60 or words < 6:
        return False
    if _TEX.search(text) or _BROKEN.search(text) or _NEVER_QUOTED.search(text):
        return False
    if not _balanced(text):
        return False
    if not _starts_a_sentence(text, 0):
        return False
    if text[-1] not in '.!?)"\'' and text[-1] != ']':
        return False
    return True


def _has_quantity(text):
    """True if the sentence holds a number that measures something: a statistic, a percentage, a
    decimal, a count of things ("69 genes") or of people. Not a date, a dose, a week number, a
    label ("receptor 1") or part of a name such as 5-HT7."""
    bare = _TIME_OR_DOSE.sub(' ', text)
    if re.search(r'\d ?%', bare) or _STATISTIC.search(bare):
        return True
    bare = _CODE_WORD.sub(' ', bare)
    if re.search(r'(?<![\w.-])\d+\.\d+', bare):
        return True
    if re.search(r'(?<![\w.-])\d[\d,]*\s+(?:[a-z-]+\s+)?[A-Za-z-]+s\b', bare):
        return True
    return bool(_NUMBER_WITH_PEOPLE.search(text))


def _primary_words(doc):
    """Words that name the primary outcome ("Y-BOCS", "MADRS"), when the abstract names one."""
    words = set()
    for part, index, text in doc.sentences():
        if part.role in ('results', 'conclusion', 'other'):
            continue
        named = _PRIMARY_NAMED.search(text)
        if not named:
            continue
        for word in re.findall(r'[A-Za-z][A-Za-z0-9-]{2,}', named.group('what')):
            if word.lower() in _PRIMARY_STOP:
                continue
            if word.isupper() or re.search(r'[A-Z].*[A-Z]|-', word) or len(word) >= 6:
                words.add(word)
    return words


def _title_words(doc):
    """The telling words of the title, cut to their first six letters, to see which finding the title is about."""
    words = set()
    for word in re.findall(r'[A-Za-z][A-Za-z-]{4,}', doc.title):
        word = word.lower()
        if word not in _TITLE_STOP:
            words.add(word[:6])
    return words


def _shared_with_title(text, title_words):
    found = set(word.lower()[:6] for word in re.findall(r'[A-Za-z][A-Za-z-]{4,}', text))
    return len(found & title_words)


# ---------------------------------------------------------------- what a finding states
#
# A paper reports many findings and the card quotes at most one, so the rules must tell which one
# the study was built to show. Each finding is sorted by what it sets beside what:
#   'groups'    one group, arm or condition against another ("than sham", "between groups")
#   'time'      the same people before and after ("from 31.4 to 22.8 after treatment")
#   'relation'  one measure against another ("correlated with", "predicted")
#   'plain'     a count or a rate with nothing beside it
# _headline() below then takes the first finding of the kind the study was designed for.

_AGAINST = re.compile(r'\b(?:compared (?:with|to)|in comparison (?:with|to)|relative to|versus|vs\.?|than)(?= )', re.I)
# "compared with baseline" is a change over time, and "more than 50%" compares nothing.
_AGAINST_A_TIME = re.compile(r' (?:(?:the|their|its|at|that|those|before|scores?|levels?|values?) )*'
                             r'(?:baseline|pre-|pre\b|preoperative|pretreatment|pre-?stimulus|before|beginning|the start|'
                             r'the end|admission|prior|during|after|post-|follow-up)', re.I)
_AGAINST_A_NUMBER = re.compile(r' (?:or equal to )?(?:[\d.<>=~$+-]|p ?[<>=]|one\b|two\b|three\b|four\b|five\b|six\b|seven\b|'
                               r'eight\b|nine\b|ten\b|half\b|twice\b|expected\b|chance\b|usual\b|normal\b)', re.I)
_BETWEEN_GROUPS = re.compile(
    r'\bbetween[- ](?:the )?(?:[\w/+-]+ ){0,6}?(?:groups?|arms|conditions|protocols|cohorts|treatments|them)\b|'
    r'\bbetween-groups?\b|\bintergroup\b|\bgroup[- ]by[- ]time\b|'
    r'\b(?:group|treatment|condition|stimulation|arm)s? ?(?:\u00d7|x|by|\*) ?(?:time|session|visit|week)\b|'
    r'\b(?:time|session|visit|week) ?(?:\u00d7|x|by|\*) ?(?:group|treatment|condition|stimulation|arm)\b|'
    r'\bdiffer(?:ed|s|ences?)? (?:significantly )?(?:between|across|among)\b|\bgroups differed\b|\bsuperior (?:to|over)\b|'
    r'\b(?:non-?)?inferior to\b|\bsuperior\b[^.;]{0,40}\bover\b|\boutperform\w*\b|\bas effective as\b|\bequivalent to\b|'
    r'\bdifferences? (?:was|were) (?:found|observed|seen|detected|noted)\b|\bdid not (?:significantly )?differ\b|'
    r'\b(?:groups|arms|conditions) (?:differed|were (?:similar|comparable|equivalent))\b', re.I)
_COMPARATIVE = re.compile(r'\b(?:greater|larger|higher|lower|smaller|fewer|better|worse|superior|inferior|faster|slower|'
                          r'stronger|weaker|longer|shorter)\b', re.I)
_GROUP_WORD = re.compile(r'\b(?:groups?|arms?|conditions?|sham|placebo|active|verum|controls(?! for)|HCs?)\b')
_NUMBER_BESIDE_NUMBER = re.compile(r'\b(?:vs\.?|versus) ?[<>~]?-?\d', re.I)
_AN_ARM = re.compile(r'\b(?:group|arm)\b', re.I)
_OVER_TIME = re.compile(
    r'\bfrom (?:baseline|pre-?\w+)\b|\bbaseline to\b|\bpre-? ?(?:to|vs\.?|versus|and)[- ]?post\b|\bbefore and after\b|'
    r'\bover time\b|\beffect of time\b|\bfrom -?\d[\d.,]*(?: ?(?:\u00b1|\+/-) ?\d[\d.,]*)? ?%?(?: \S+){0,6}? to -?\d|'
    r'\bafter\b|\bfollowing\b|\bduring\b|\bpost-?(?:treatment|operative\w*|intervention|stimulation|surgery|surgical\w*)\b|'
    r'\bfollow-up\b|\bat (?:endpoint|the end of treatment)\b|'
    r'\bat (?:\d+|one|two|three|six|twelve) (?:weeks?|months?|years?)\b|'
    r'\b(?:compared (?:with|to)|relative to|versus|vs\.?|than) (?:(?:the|their|its|at|that at|those at|before) )*'
    r'(?:baseline|pre-|pre\b|preoperative|pretreatment|before|beginning|the start)', re.I)
_RELATION = re.compile(r'\bcorrelat\w+|(?<![\w-])associat\w+ (?:with|between)\b|\bassociations?\b|\bpredict\w+|\brelated to\b|'
                       r'\brelationship\b|\b(?:mediat|moderat)(?:ed|es|ing|ion|ors?)\b|\brisk factors?\b|\bimpact(?:ed|s)?\b|'
                       r'\binfluenc(?:ed|es)\b', re.I)
# A title that says the paper is about how one measure goes with another.
_RELATION_IN_THE_TITLE = re.compile(r'\bcorrelat\w+|(?<![\w-])associat\w+|\bpredict\w+|\blinks?\b|\blinked\b|\blinking\b|\brelated to\b|'
                                    r'(?<![\w-])relation(?:s|ships?)?\b|\b(?:mediat|moderat)(?:ed|es|ing|ion|ors?)\b|\brisk factors?\b|'
                                    r'\bscales? with\b|\b(?:effects?|impact|influence|role) of (?:[\w-]+ ){1,6}?(?:on|in) (?:[\w-]+ ){0,4}?'
                                    r'(?:response|outcomes?)\b', re.I)
_AFTER_TREATMENT = re.compile(r'\b(?:after|following|post)[- ]?(?:[\w-]+ ){0,3}?(?:treatment|intervention|therapy|sessions?|'
                              r'stimulation|course|rTMS|TMS|iTBS|cTBS|tDCS|tACS|ECT|DBS)\b', re.I)
# A finding about a part of the sample is never the headline.
_PART_OF_THE_SAMPLE = re.compile(
    r'^(?:among|within|in|for) (?:the |those |a |an |all )?(?:subset|subgroup|subsample|sub-sample|responders|non-?responders|'
    r'completers|women|men|males|females|(?:patients|participants|individuals|those|subjects) (?:who|that|with (?:high|low|'
    r'higher|lower)))\b|'
    r'\b\d+ (?:out )?of (?:the )?\d+ (?:[\w-]+ )?(?:patients|participants|subjects|individuals|cases) (?:who|that|with)\b', re.I)
# What the groups were like before anything was done: true by selection, not a finding.
_AT_THE_START = re.compile(r'\bat (?:baseline|study entry|enrol?lment|admission|intake)\b|\bbaseline (?:characteristics|'
                           r'differences?|scores? (?:were|did)|levels? (?:were|did))', re.I)
_LATER = re.compile(r'\b(?:after|following|post\w*|follow-up|from baseline|changes?|changed|weeks?|months?|endpoint|end of|'
                    r'over time|later|subsequent\w*|predict\w*|decreas\w+|increas\w+|improv\w+|reduc\w+|declin\w+)\b', re.I)
_HEALTHY_PEOPLE = re.compile(r'\bhealthy\b|\bHCs?\b|\b(?:typically developing|neurotypical|non-?clinical)\b')
_TREATMENT_SAID = re.compile(r'\b(?:after|following|post\w*|treat\w+|stimulat\w+|interven\w+|therap\w+|sessions?|sham|active|'
                             r'placebo|respon\w+|remi\w+)\b', re.I)
# A pooled effect: what a meta-analysis found.
_POOLED_NUMBER = re.compile(r'\b(?:SMD|WMD|MD|OR|RR|HR|ES)\b ?[=:,(]? ?-?\d|\b[gd] ?= ?-?\d|\bHedges\'? ?g\b|\bCohen\'?s d\b|'
                            r'\bpooled\b|\b(?:odds|risk|hazard) ratio\b|\bmean difference\b|\beffect sizes?\b', re.I)
# Words that show a study was built to set groups against each other.
_COMPARES_IN_THE_TITLE = re.compile(r'\bcompar\w+|\bversus\b|\bvs\.?(?= )|\bdifferen\w+ (?:between|among|in|of)\b|'
                                    r'\bcontrolled\b|\bhead-to-head\b', re.I)
_COMPARISON_GROUP = re.compile(r'\bcontrol (?:group|arm|condition|subjects|participants)\b|\bcontrols\b(?! for)|\bHCs?\b|'
                               r'\bsham\b|\bplacebo\b|\bcomparison group\b|\b(?:two|three|four|both) (?:[\w-]+ )?(?:groups|arms)\b|'
                               r'\brandomly (?:assigned|allocated|divided)\b|\bwait-?list\b|\btreatment as usual\b|'
                               r'\bhealthy (?:volunteers|participants|subjects|individuals|adults)\b')


def _first_clause(text):
    """The sentence up to its first semicolon outside brackets."""
    return _clauses(text)[0][1]


def _sets_groups_against(text):
    """True if the sentence sets one group, arm or condition against another."""
    for found in _AGAINST.finditer(text):
        after = text[found.end():]
        if found.group(0).lower() == 'than' and re.search(r'\b(?:rather|other)\s*$', text[:found.start()], re.I):
            continue
        if _AGAINST_A_TIME.match(after) or _AGAINST_A_NUMBER.match(after):
            continue
        return True
    for found in _BETWEEN_GROUPS.finditer(text):
        if not _AGAINST_A_TIME.match(text[found.end():]):
            return True
    # "The active group had a greater reduction (p = 0.01)".
    if _COMPARATIVE.search(text) and _GROUP_WORD.search(text):
        return True
    # "29.0 on stimulation versus 35.2 off": two numbers side by side are two groups or conditions,
    # unless the sentence is about one arm ("the active group fell (5.3 vs. 3.9 days)": before and after).
    if _NUMBER_BESIDE_NUMBER.search(text) and (_COMPARATIVE.search(text) or len(_AN_ARM.findall(text)) != 1):
        return True
    return False


def _what_it_states(text):
    """'groups', 'relation', 'time' or 'plain': see the note above."""
    if _sets_groups_against(text):
        return 'groups'
    if _RELATION.search(text):
        return 'relation'
    if _OVER_TIME.search(text):
        return 'time'
    return 'plain'


_BOTH_OUTCOMES = re.compile(r'\bprimary\b.*\b(?:or|and|nor)\b.*\bsecondary\b', re.I)
# True statements that are not what the paper found: whether people guessed their treatment (a check on the
# blinding), and what the stress model did to the animals before anything was tried on them. The second one
# reads as if the treatment had made them worse.
_BESIDE_THE_POINT = re.compile(
    r'\b(?:treatment|allocation) guess\w*|\bguess\w* (?:the |their )?(?:treatment|(?:group )?allocation|assignment)\b|'
    r'\b(?:CUMS|CMS|CUS|chronic (?:unpredictable )?(?:mild )?stress)(?: exposure)? (?:significantly )?'
    r'(?:increased|reduced|decreased|induced|impaired|caused|produced)\b', re.I)


def _reports_a_result(text):
    """True if the sentence reports a result of this study: not a method, not the flow of
    participants, not a secondary or partial analysis, not the state before treatment."""
    if _NOT_A_FINDING.search(text) or _FLOW.search(text) or _BESIDE_THE_POINT.search(text):
        return False
    if _QUALITY.search(text) and not _POOLED_EFFECT.search(text):
        return False
    if _PART_OF_THE_SAMPLE.search(text):
        return False
    # "No difference in the primary or the secondary outcomes" is the headline of a trial that found nothing.
    if _SECONDARY_FINDING.search(_first_clause(text)) and not (_BOTH_OUTCOMES.search(text) and _NULL.search(text)):
        return False
    if _AT_THE_START.search(text) and not _LATER.search(text):
        return False
    return True


def _stands_alone(text):
    """False if the sentence cannot be read without the one before it ("These proportions ...")."""
    if _NEEDS_THE_SENTENCE_BEFORE.search(_first_clause(text)):
        return False
    return not re.search(r'\b(?:of|in|among|for) (?:those|these|them)\b', text, re.I)


def _is_finding(text, primary, safety_is_the_point, strict, trial=False):
    """True if the sentence is a finding of this study with a number and a direction, or an
    explicit null about what the paper set out to test."""
    if not _reports_a_result(text):
        return False
    null = bool(_NULL.search(text))
    quantity = _has_quantity(text)
    direction = bool(_DIRECTION.search(text))
    statistic = bool(_STATISTIC.search(_TIME_OR_DOSE.sub(' ', text)))
    if not (quantity and direction):
        # A null without a number counts only when it is plainly the headline: the primary outcome,
        # or the comparison between the arms of a trial.
        if not null:
            return False
        between_arms = trial and re.search(r'\b(?:sham|placebo|controls?|groups?|conditions?|arms?|between)\b', text, re.I)
        if not (_names_primary(text, primary) or between_arms):
            return False
    if strict and not (statistic or (null and _FINDING_VERB.search(text)) or (quantity and _FINDING_VERB.search(text))):
        return False
    if strict and re.search(r'\b(?:may|might|could|should|would)\b', text, re.I):
        return False                                      # a guess about the future is not a finding
    if _SAFETY.search(text) and not safety_is_the_point and not _EFFICACY.search(text):
        return False
    return True


def _names_primary(text, primary):
    if re.search(r'\bprimary (?:outcome|end ?point|efficacy|measure|analys[ei]s)', text, re.I):
        return True
    return any(re.search(r'(?<![\w-])%s(?![\w-])' % re.escape(word), text) for word in primary)


_RESTATES_THE_AIM = re.compile(
    r'^(?:this|the present|the current|our) (?:[\w-]+ )?(?:study|work|paper|review|article|trial|report|analysis) '
    r'(?:systematically |comprehensively |also |thus )?(?:explored|examined|investigated|evaluated|assessed|aimed|reviewed|'
    r'summari[sz]ed|described|analy[sz]ed|compared|sought|presents?|presented|provides an overview|is the first|was the first)\b', re.I)


def _conclusion_ok(text):
    """May this sentence stand as "Authors conclude"? Not a wish for more research, not a restated aim."""
    return _quotable(text) and not _ONLY_A_WISH.search(text) and not _NOT_A_FINDING.search(text) and \
        not _RESTATES_THE_AIM.search(text)


def _built_to_compare(doc, design, sentences):
    """True if the study was built to set groups against each other: a controlled trial, a title
    that says "versus", or a comparison group named where the paper describes its own work."""
    if re.match(r'Randomised|Sham-controlled|Placebo-controlled|Blinded crossover|Case-control', design or ''):
        return True
    if _COMPARES_IN_THE_TITLE.search(doc.title):
        return True
    for part, index, text in sentences:
        if part.role in ('other', 'conclusion') or _NOT_THIS_STUDY.search(text):
            continue
        if part.role == 'background' and not _AIM_WORDS.search(text) and not re.search(r'\bcompare\b', text, re.I):
            continue
        if _COMPARISON_GROUP.search(text):
            return True
        if (part.role in ('background', 'methods') or _NOT_A_FINDING.search(text)) and _sets_groups_against(text):
            return True                                   # the aim or the method is a comparison
    return False


def _sentence(doc, kind, retracted, design=None, intervention=None):
    """The quoted sentence: {"k": "Result" | "Authors conclude", "s": sentence} or None.

    A "Result" is the finding the study was built to show, and nothing less:
      a study with groups     the first finding that sets the groups against each other (on the
                              primary outcome, or active against sham, when a sentence says so);
      a meta-analysis         its first finding, if that is a pooled effect;
      a study without groups  its first finding, if that is a change from before to after, a
                              comparison, about what the title names, or announced ("we found").
    A finding about one arm, about a part of the sample, about the groups before treatment, or a
    correlation in a study with groups is never quoted. When no finding of the wanted kind has a
    number, or the wanted one cannot be quoted, the conclusion is shown instead."""
    if retracted or not doc.has_abstract or kind in ('none', 'notice', 'protocol'):
        return None
    primary = _primary_words(doc)
    title_words = _title_words(doc)
    safety_point = bool(_SAFETY_STUDY.search(doc.title)) or any(_SAFETY_STUDY.search(word) for word in primary)
    may_have_result = kind not in ('review', 'viewpoint', 'framework', 'guideline', 'letter', 'systematic')
    reported = []                                         # every sentence where results are reported: (part, index, strict)
    own = []                                              # every sentence about the study itself
    conclusions = []                                      # (rank, part, index)

    if doc.labelled:
        own = doc.sentences()
        for part in doc.parts:
            if part.role != 'results':
                continue
            mixed = bool(re.search(r'METHOD|DISCUSSION|CONCLUSION', part.label))
            for index in range(len(part.sentences)):
                reported.append((part, index, mixed))
        for part in doc.parts:
            if part.role != 'conclusion' or 'RESULT' in part.label:
                continue
            rank = 0 if 'CONCLUSION' in part.label else (1 if 'INTERPRETATION' in part.label else 2)
            for index in range(min(2, len(part.sentences))):
                if _conclusion_ok(part.sentence(index)):
                    conclusions.append((rank + index * 0.1, part, index))
                    break
    else:
        everything = doc.sentences()
        total = len(everything)
        opening = None
        for position, (part, index, text) in enumerate(everything):
            if _STUDY_OPENING.search(text):
                opening = position
                break
        first_conclusion = None
        for position, (part, index, text) in enumerate(everything):
            explicit = re.match(r'(?:in conclusion|we conclude|in summary|to conclude)\b', text, re.I)
            if position < max(1, total - 4) and not explicit:
                continue
            if opening is not None and position <= opening:
                continue
            if explicit or (_CONCLUSION_OPENING.search(text) and _CONCLUSION_VERB.search(text) and
                            not _REPORTS_A_FINDING.search(text) and
                            not _AIM_WORDS.search(' '.join(text.split()[:14]))):
                first_conclusion = position
                break
        if first_conclusion is not None:
            part, index, text = everything[first_conclusion]
            if _conclusion_ok(text):
                conclusions.append((0, part, index))
        if opening is not None:
            stop = first_conclusion if first_conclusion is not None else total
            own = everything[opening:stop]
            for position in range(opening, stop):
                part, index, text = everything[position]
                if position == opening and not _OPENS_WITH_A_FINDING.search(text):
                    continue                              # the sentence that states the aim is not a finding
                reported.append((part, index, True))

    chosen = None
    if reported and may_have_result:
        chosen = _headline(doc, kind, design, intervention, reported, own, primary, title_words, safety_point)
    if chosen:
        part, index = chosen
        return _quote(doc, part, index, 'Result')
    if conclusions:
        conclusions.sort(key=lambda item: item[0])
        rank, part, index = conclusions[0]
        return _quote(doc, part, index, 'Authors conclude')
    return None


def _headline(doc, kind, design, intervention, reported, own, primary, title_words, safety_point):
    """The one finding that may be quoted as the "Result": (part, index) or None."""
    treated = intervention and any(_AFTER_TREATMENT.search(part.sentence(index)) for part, index, strict in reported)
    read = []                                             # (part, index, text, what it states, is it a finding)
    for part, index, strict in reported:
        text = part.sentence(index)
        states = _what_it_states(text)
        if states == 'groups' and treated and _HEALTHY_PEOPLE.search(text) and not _TREATMENT_SAID.search(text) \
                and not _mentions(doc, _INTERVENTIONS, text):
            continue                                      # patients against healthy people, before the treatment
        if not _reports_a_result(text):
            continue
        finding = _is_finding(text, primary, safety_point, strict, trial=kind == 'trial')
        read.append((part, index, text, states, finding))
    findings = [item for item in read if item[4]]
    if not findings:
        return None
    relation_wanted = bool(_RELATION_IN_THE_TITLE.search(doc.title))
    named = [item for item in findings if _names_primary(item[2], primary)]

    chosen = None
    if kind == 'meta':
        # The first finding of a meta-analysis is its pooled effect, or there is nothing to show.
        first = findings[0]
        if _POOLED_NUMBER.search(first[2]) or first[3] == 'groups':
            chosen = first
    elif _built_to_compare(doc, design, own):
        # The first finding that sets the groups against each other. When findings name the primary
        # outcome, only a comparison on that outcome will do. Otherwise active against sham comes
        # first if a sentence says so ("placebo and control groups did not differ" sets two control
        # arms against each other and is not that sentence).
        wanted = [item for item in findings if item[3] == 'groups' or (relation_wanted and item[3] == 'relation')]
        against_sham = [item for item in wanted if item[3] == 'groups' and re.search(r'\b(?:sham|placebo)\b', item[2], re.I)
                        and not re.search(r'\bcontrols?\b', item[2], re.I)]
        tiers = [[item for item in wanted if item in named]] if named else [against_sham, wanted]
        for tier in tiers:
            if tier:
                chosen = tier[0]
                break
        # A null without a number ("the groups did not differ") is the headline only when it is the
        # first comparison reported.
        if chosen and not _has_quantity(chosen[2]) and \
                any(item[3] == 'groups' for item in read[:read.index(chosen)]):
            return None
    elif named:
        chosen = named[0]
    else:
        # No groups by design: the first finding reported is the headline, if the rules can tell
        # what it is. A comparison stated before it without a number is the headline instead.
        if relation_wanted:                               # the title is about how two measures go together
            findings = [item for item in findings if item[3] in ('relation', 'groups')]
        first = findings[0] if findings else None
        for item in read:
            if item is first:
                break
            if item[3] == 'groups':
                return None
        if first and (first[3] in ('groups', 'time') or (first[3] == 'relation' and relation_wanted)
                      or _shared_with_title(first[2], title_words) >= 2 or _OPENS_WITH_A_FINDING.search(first[2])):
            chosen = first
    if not chosen:
        return None
    # The headline is shown or nothing is: when it cannot be quoted (too long, broken markup, or
    # it leans on the sentence before), a lesser finding must not stand in for it.
    if not _quotable(chosen[2]) or not _stands_alone(chosen[2]):
        return None
    return chosen[0], chosen[1]


def _quote(doc, part, index, kind):
    text = part.original(index)
    if doc.marked_up and text not in doc.raw_abstract:
        return None                                       # the abstract had tags inside this sentence
    return {'k': kind, 's': text}


# ====================================================================== 9. Flag

def _notice_source(notice):
    source = str(notice.get('source') or '')
    source = re.split(r'\s+doi:', source)[0].strip().rstrip('.')
    return source


def _flag(paper, design):
    """(flag text or None, True if the abstract must not be trusted for numbers or quotations)."""
    pubtypes = set(str(p).lower() for p in (paper.get('pubtypes') or []))
    notices = [n for n in (paper.get('notices') or []) if isinstance(n, dict)]
    kinds = {}
    for notice in notices:
        kinds.setdefault(str(notice.get('type') or ''), notice)
    if 'RetractionIn' in kinds or 'retracted publication' in pubtypes:
        return 'Retracted', True
    if 'RetractedandRepublishedIn' in kinds:
        return 'Replaced: retracted and republished', True
    if 'CorrectedandRepublishedIn' in kinds:
        return 'Replaced: corrected and republished', True
    if 'PartialRetractionIn' in kinds:
        return 'Partly retracted', True
    if 'ExpressionOfConcernIn' in kinds:
        return 'Expression of concern', False
    if 'ErratumIn' in kinds:
        where = _notice_source(kinds['ErratumIn'])
        return ('Corrected: notice in ' + where if where else 'Corrected'), False
    if paper.get('preprint') or 'preprint' in pubtypes or paper.get('source') in ('biorxiv', 'medrxiv', 'psyarxiv'):
        return 'Preprint', False
    if design == 'Single case':
        return 'Single case', False
    return None, False


# ====================================================================== 10. Together

def card_slots(paper):
    """The five slots by name (None where blank), the sentence and the flag. card_facts() is the
    same thing as the list the page shows; tests and repairs read this one."""
    doc = _Doc(paper)
    design, kind = _design(doc)
    flag, distrust = _flag(paper, design)
    participants = None if distrust else _participants(doc, kind)
    intervention = _intervention(doc, kind) if kind not in ('none', 'notice') else None
    task = _task(doc, kind)
    signal = _signal(doc, kind)
    target = _target(doc, kind, intervention, signal)
    crossover = _BLIND_CROSSOVER.search(doc.abstract) if design == 'Blinded crossover' else None
    if crossover and crossover.group(2) and participants:
        whole = to_number(participants.split(' ')[0])
        part = int(crossover.group(2))
        if whole and part < whole:
            design = 'Blinded crossover in %d of %s' % (part, _show_number(whole))
    if distrust and design and re.search(r'\d', design):
        design = re.sub(r',? ?\d.*$', '', design) or None
    doing = intervention
    if task:
        doing = (intervention + ', ' + task) if intervention else task
    return {'design': design or None, 'participants': participants, 'intervention': doing, 'target': target,
            'signal': signal, 'q': _sentence(doc, kind, distrust, design, intervention), 'flag': flag}


def card_facts(paper):
    """The facts line, the quoted sentence and the flag of one paper (see the top of this file)."""
    try:
        slots = card_slots(paper)
    except Exception:
        # A rule that trips shows nothing and never stops the job. The flag is read again on its
        # own, so that a retraction is not left unmarked because some other rule failed.
        try:
            flag = _flag(paper, '')[0]
        except Exception:
            flag = None
        return {'facts': [], 'q': None, 'flag': flag}
    facts = [slots[name] for name in ('design', 'participants', 'intervention', 'target', 'signal') if slots[name]]
    return {'facts': facts, 'q': slots['q'], 'flag': slots['flag']}

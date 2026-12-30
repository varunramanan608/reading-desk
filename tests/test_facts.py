"""Tests of job/lib/facts.py: the facts line and the quoted sentence of a card.

Every abstract in this file is invented. Each one is written to keep alive a mistake that the
rules once made on a real paper, so the notes say what went wrong, not which paper it was.
The rule under test: a blank slot is right, a wrong word is a fault.

Run it alone with:   python3 tests/test_facts.py
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if os.path.join(ROOT, 'job') not in sys.path:
    sys.path.insert(0, os.path.join(ROOT, 'job'))

from lib import facts                                    # noqa: E402


def paper(title, abstract=None, pubtypes=None, notices=None, **more):
    """An invented paper in the job's shape. abstract: a list of (label, text) pairs, or one string."""
    if isinstance(abstract, list):
        abstract = [{'label': label, 'text': text} for label, text in abstract]
    record = {'title': title, 'abstract': abstract or [], 'pubtypes': pubtypes or ['Journal Article'],
              'notices': notices or []}
    record.update(more)
    return record


def whole_abstract(record):
    if isinstance(record['abstract'], str):
        return record['abstract']
    return ' '.join(part['text'] for part in record['abstract'])


class Slots(unittest.TestCase):
    """Helpers: read the slots by name, and say what was found when a test fails."""

    def slots(self, record):
        return facts.card_slots(record)

    def line(self, record):
        return ' | '.join(facts.card_facts(record)['facts'])

    def assertNothingWith(self, record, *words):
        line = self.line(record).lower()
        for word in words:
            self.assertNotIn(str(word).lower(), line, 'the facts line must not say %r: %s' % (word, line))


# ---------------------------------------------------------------- design

class Design(Slots):

    def test_one_patient_with_randomised_stimulation_is_a_single_case(self):
        record = paper(
            'Intracranial mapping to choose a stimulation target for adaptive deep brain stimulation in chronic facial pain.',
            [('OBJECTIVES', 'Deep brain stimulation for pain has given mixed results. We set out to find a marker and a target before the implant.'),
             ('MATERIALS AND METHODS', 'We performed a ten-day recording study in a 71-year-old woman with facial pain of eleven years. '
                                       'Pain ratings and recordings were taken from 12 electrodes. Stimulation at each site was randomized and blinded.'),
             ('RESULTS', 'High-distress states were associated with lower alpha power in the anterior insula (area under the curve 0.81).'),
             ('CONCLUSIONS', 'The recordings guided the implant of a sensing device.')])
        slots = self.slots(record)
        self.assertEqual(slots['design'], 'Single case')
        self.assertIsNone(slots['participants'])
        self.assertEqual(slots['flag'], 'Single case')
        self.assertNothingWith(record, 'randomised', 'randomized')

    def test_a_case_report_by_label_is_a_single_case(self):
        record = paper(
            'Case Report: Four-lead deep brain stimulation of two targets in treatment-resistant depression.',
            [('BACKGROUND', 'Stimulation at two targets in one patient has rarely been described.'),
             ('CASE PRESENTATION', 'A woman in her mid-forties with depression since her teens received four leads connected to one generator.'),
             ('OUTCOMES', 'The depression score fell from 19 at baseline to 6 at 6 months and rose to 11 at 12 months.'),
             ('CONCLUSION', 'Stimulation at two targets was feasible over 12 months and points to future designs with a blinded crossover.')],
            pubtypes=['Case Reports', 'Journal Article'])
        slots = self.slots(record)
        self.assertEqual(slots['design'], 'Single case')
        self.assertEqual(slots['q'], {'k': 'Result', 's': 'The depression score fell from 19 at baseline to 6 at 6 months and rose to 11 at 12 months.'})

    def test_a_viewpoint_that_mentions_trials_is_not_a_trial(self):
        record = paper(
            'Priming the brain state: a sequential way to improve magnetic stimulation in psychiatry.',
            'Magnetic stimulation is an accepted treatment, but its effect depends on the state of the brain. '
            'This article is a viewpoint, written as a narrative; it is not a full account of what has been published. '
            'We leaned on a few well-known randomized clinical trials and on reports of combined treatments. '
            'The purpose of this viewpoint is to propose a framework, not to give clinical recommendations.',
            pubtypes=['Journal Article', 'Review'])
        slots = self.slots(record)
        self.assertIn(slots['design'], ('Viewpoint', 'Review'))
        self.assertIsNone(slots['participants'])
        self.assertIsNone(slots['q'])
        self.assertNothingWith(record, 'randomised')

    def test_open_label_study_that_announces_a_randomised_trial(self):
        record = paper(
            'Safety and feasibility of accumbens deep brain stimulation for treatment-refractory stimulant use disorder.',
            [('OBJECTIVE', 'New treatments are needed. The objective was to test the safety of deep brain stimulation (DBS) of the nucleus accumbens (NAc).'),
             ('METHODS', 'This was a prospective, open-label study with a single arm: people with long-standing stimulant use disorder had DBS of the NAc.'),
             ('RESULTS', 'Four men were enrolled; all came through surgery well. Two of them stayed abstinent for > 900 and > 400 days, with lower craving.'),
             ('CONCLUSIONS', 'DBS of the NAc was safe and feasible. A larger randomized trial with a sham arm is now being set up.')])
        slots = self.slots(record)
        self.assertEqual(slots['design'], 'Open label')
        self.assertEqual(slots['participants'], '4 men')
        self.assertEqual(slots['target'], 'nucleus accumbens')
        self.assertNothingWith(record, 'randomised', 'sham')

    def test_blinded_crossover_without_a_trial_label(self):
        record = paper(
            'Electrical stimulation in the bed nucleus of the stria terminalis relieves severe obsessive-compulsive disorder.',
            'We first suggested deep brain stimulation for the most severe obsessive-compulsive disorder (OCD) long ago. '
            'Here, 26 OCD patients were followed for years after electrical stimulation in the bed nucleus of the stria terminalis (BST) began. '
            'We find that stimulation significantly decreases obsessions and compulsions in a blinded crossover trial (n=15), after 4 years (n=19), and at last follow-up (n=26). '
            'We conclude that the BST is a promising place to stimulate when nothing else has helped.')
        slots = self.slots(record)
        self.assertEqual(slots['design'], 'Blinded crossover in 15 of 26')
        self.assertEqual(slots['participants'], '26 patients')
        self.assertEqual(slots['intervention'], 'DBS')
        self.assertEqual(slots['target'], 'bed nucleus of the stria terminalis')

    def test_a_letter_that_pubmed_calls_a_randomised_trial(self):
        record = paper(
            'Electrical stimulation in anterior limbs of internal capsules in patients with a compulsive disorder.',
            'Long-term electrical stimulation was tried in place of a lesion in four patients who had been ill for years. Three of them were better afterwards.',
            pubtypes=['Clinical Trial', 'Letter', 'Randomized Controlled Trial'])
        slots = self.slots(record)
        self.assertEqual(slots['design'], 'Letter')
        self.assertIsNone(slots['participants'])
        self.assertNothingWith(record, 'randomised')

    def test_a_letter_without_an_abstract(self):
        record = paper('Precise to the millimetre? Uncertainty in connectomic targeting for deep brain stimulation.', [], pubtypes=['Letter'])
        self.assertEqual(facts.card_facts(record), {'facts': ['Letter, no abstract'], 'q': None, 'flag': None})

    def test_randomised_sham_controlled_trial(self):
        record = paper(
            'Direct current stimulation-primed continuous theta burst stimulation of the left orbitofrontal cortex in '
            'obsessive-compulsive disorder: a randomised, double-blind, sham-controlled pilot trial.',
            [('OBJECTIVE', 'This randomised, double-blind, sham-controlled pilot trial evaluated primed theta burst stimulation in obsessive-compulsive disorder.'),
             ('METHODS', 'Thirty-two patients on stable medication were block-randomised to real or sham stimulation. '
                         'Each arm had 10 sessions in 2 weeks. The primary outcome was the Y-BOCS.'),
             ('RESULTS', 'Both arms got better on every measure. '
                         'Active stimulation was not better than sham on the Y-BOCS at day 30 (adjusted difference 0.11; 95% CI -2.40 to 2.62; p = 0.93). '
                         'Anxiety scores favoured active stimulation (-1.80; 95% CI -3.10 to -0.50; p = 0.03). No serious adverse events occurred.'),
             ('CONCLUSIONS', 'Primed theta burst stimulation was safe but not better than sham for core symptoms.')],
            pubtypes=['Journal Article', 'Randomized Controlled Trial'])
        out = facts.card_facts(record)
        self.assertEqual(out['facts'][:2], ['Randomised, sham-controlled', '32 patients'])
        self.assertEqual(self.slots(record)['target'], 'orbitofrontal cortex')
        self.assertEqual(out['q'], {'k': 'Result', 's': 'Active stimulation was not better than sham on the Y-BOCS at day 30 '
                                                        '(adjusted difference 0.11; 95% CI -2.40 to 2.62; p = 0.93).'})

    def test_secondary_analysis_of_a_trial_does_not_start_with_randomised(self):
        record = paper(
            'Effects of heated exercise on salivary cortisol in adults with depression: A secondary analysis of a randomized controlled trial.',
            [('METHODS', 'Eighty adults with low mood were randomized to 8 weeks of exercise ( n = 40 ) or to wait ( n = 40 ).'),
             ('RESULTS', 'The interaction was not statistically significant for morning cortisol ( b = - 0.41 , 95% CI: - 1.20 , 0.33 ; p = 0.25 ).'),
             ('CONCLUSIONS', 'The study did not detect differences between the groups in cortisol change.')])
        slots = self.slots(record)
        self.assertEqual(slots['design'], 'Secondary analysis of a randomised trial')
        self.assertEqual(slots['participants'], '80 adults')
        # The result sentence carries broken markup (spaces inside the brackets), so the conclusion is shown.
        self.assertEqual(slots['q'], {'k': 'Authors conclude', 's': 'The study did not detect differences between the groups in cortisol change.'})

    def test_data_taken_from_a_trial_is_not_a_trial(self):
        record = paper(
            'Connectivity of transcranial magnetic stimulation targets as a marker of response in obsessive-compulsive disorder.',
            'Functional connectivity may shape the effect of repetitive transcranial magnetic stimulation (rTMS). '
            'Using a reference dataset (N = 402), we built normative networks for three regions that had been the targets in a randomized clinical trial of rTMS. '
            'In this sample, we examined outcomes in people who had rTMS over the left DLPFC (N = 18), left preSMA (N = 21), or vertex (N = 20), '
            'alongside exposure and response prevention (ERP). '
            'In the DLPFC group, stronger connectivity went with greater improvement (t = 2.20, p = .04). '
            'In the preSMA group, the association ran the other way. '
            'Our results show that connectivity is associated with outcomes of combined rTMS and ERP.')
        slots = self.slots(record)
        self.assertIsNone(slots['design'])
        self.assertIsNone(slots['participants'])
        self.assertEqual(slots['intervention'], 'rTMS with exposure therapy')
        self.assertEqual(slots['target'], 'DLPFC and preSMA')
        self.assertNothingWith(record, 402, 'randomised')

    def test_mendelian_randomisation_and_randomised_order_are_not_trials(self):
        genes = paper('Environmental factors and tic disorders: a two-sample Mendelian randomization analysis.',
                      [('METHODS', 'We applied two-sample Mendelian randomization with genetic variants as instruments.'),
                       ('RESULTS', 'Neuroticism was a risk factor (OR = 2.10, p = 0.001).')])
        self.assertEqual(self.slots(genes)['design'], 'Mendelian randomisation')
        order = paper('Stimulation frequency and working memory in healthy adults.',
                      [('METHODS', 'Twenty adults took part in three sessions; the order of the conditions was randomized across participants.'),
                       ('RESULTS', 'Accuracy was higher at 10 Hz than at 1 Hz (p = 0.02).')])
        self.assertNothingWith(order, 'randomised')

    def test_a_nonrandomised_study_never_says_randomised(self):
        record = paper('Sixteen weeks of therapy or medication in obsessive-compulsive disorder.',
                       [('METHODS', 'In a nonrandomized comparison, thirty-four patients were treated with therapy or with medication for sixteen weeks.'),
                        ('RESULTS', 'Symptoms decreased in both groups (p < 0.001).')],
                       pubtypes=['Journal Article', 'Randomized Controlled Trial'])
        self.assertNothingWith(record, 'randomised')
        self.assertEqual(self.slots(record)['participants'], '34 patients')

    def test_schedule_called_a_protocol_is_not_a_study_protocol(self):
        trial = paper('A randomized double-blind sham-controlled preliminary study of a 5-week protocol of repetitive transcranial magnetic '
                      'stimulation (rTMS) combined with cognitive behavioral therapy (CBT) for gambling disorder.',
                      'This preliminary study aims to test rTMS with CBT. Twenty seven participants were randomly assigned to active or sham rTMS for five weeks, with CBT for all. '
                      'This protocol was well tolerated. Both groups improved. However, the active and sham groups did not differ significantly on the symptom scale. '
                      'The results suggest that rTMS may add to CBT.')
        slots = self.slots(trial)
        self.assertEqual(slots['design'], 'Randomised, sham-controlled')
        self.assertEqual(slots['participants'], '27 participants')
        self.assertEqual(slots['intervention'], 'rTMS with CBT')
        self.assertEqual(slots['q'], {'k': 'Result', 's': 'However, the active and sham groups did not differ significantly on the symptom scale.'})
        review = paper('Non-invasive brain stimulation for tics: a systematic review of protocol heterogeneity and personalized targets.',
                       'A literature search was conducted. Forty-one studies involving 1,502 participants were included. '
                       'Current evidence supports stimulation as a possibly effective added treatment.',
                       pubtypes=['Journal Article', 'Systematic Review'])
        slots = self.slots(review)
        self.assertEqual(slots['design'], 'Systematic review, 41 studies')
        self.assertEqual(slots['participants'], '1,502 participants')

    def test_a_real_protocol_gets_no_number_and_no_sentence(self):
        record = paper('Theta burst stimulation for low mood in early dementia: protocol for a single-arm feasibility study.',
                       [('METHODS', 'Fifty patients will be recruited. Participants will receive 20 sessions. The primary outcome will be the change in mood score.'),
                        ('DISCUSSION', 'This study will show whether a larger trial is feasible.')])
        self.assertEqual(facts.card_facts(record), {'facts': ['Study protocol', 'theta burst stimulation'], 'q': None, 'flag': None})

    def test_a_plan_written_as_a_trial_is_a_protocol(self):
        """Trials that had not reported were shown as randomised trials, with their aim as "Authors conclude"."""
        plan = paper('Rhythm-timed stimulation for low mood: a randomized controlled trial comparing two timings.',
                     'Background: Low mood is common. Methods: Using a new timer this study will investigate two timings in 30 patients with low mood. '
                     'In the first arm, pulses will be timed to the rhythm. The control condition will consist of untimed pulses. The treatment will be given '
                     'for four weeks. Discussion: The aim of the study is to gain first evidence for timed pulses in a double-blind randomized pilot trial.',
                     ['Journal Article', 'Randomized Controlled Trial'])
        titled = paper('Two-sided pulses beside talking therapy for low mood: methods and design of a randomized, sham-controlled study.',
                       'Talking therapy may be helped by stimulation. About 100 patients take part. Real and sham pulses are compared.')
        last_word = paper('Pulses to a chosen parietal spot in restrictive eating: a randomized, double-blind, sham-controlled protocol.',
                          'Restrictive eating is hard to treat. Real and sham pulses are compared in 30 adults.')
        says_so = paper('REWARD-X: stimulation effects in young people with low mood.',
                        'Methods: This protocol describes a double-blind, randomized, sham-controlled trial in young people with low mood. '
                        'Discussion: This study provides new insight into how stimulation works.')
        for record in (plan, titled, last_word, says_so):
            slots = self.slots(record)
            self.assertEqual(slots['design'], 'Study protocol', record['title'])
            self.assertIsNone(slots['q'], record['title'])
        done = paper('Pulses for low mood: a randomized trial of a high-dose protocol.',
                     'Methods: Sixty patients with low mood were randomized to real or sham pulses. Results: Scores fell more with real than sham pulses '
                     '(10.1 vs 4.2 points, p = 0.01). Conclusions: Larger trials will be needed.')
        self.assertNotEqual(self.slots(done)['design'], 'Study protocol')

    def test_the_result_is_the_result_and_not_what_stands_beside_it(self):
        """A trial that failed on its primary outcome was quoted on who had guessed the treatment; a stimulation study
        in rats on what the stress had done to them; a comparison on how its cohort was made up."""
        null = paper('Home stimulation for young people with poor attention: a randomized sham-controlled trial.',
                     "Methods: The primary outcome was the memory score. Results: No significant between-group differences were observed for the primary memory "
                     'score after the intervention (mean difference, -0.10; 95% CI, -0.40 to 0.20; P = .50) or secondary memory outcomes. Treatment guesses '
                     'were not associated with actual allocation among participants (guessed by 6 of 17 [35%] vs 8 of 19 [42%]). '
                     'Conclusions: Home stimulation was well tolerated.', ['Journal Article', 'Randomized Controlled Trial'])
        self.assertIn('primary memory score', self.slots(null)['q']['s'])
        stressed = paper('Deep brain stimulation of a fibre bundle in a stress model of low mood.',
                         'Rats were divided into four groups. Compared with non-stressed controls, CUMS increased immobility and reduced sucrose '
                         'preference (all p < 0.05). Stimulation for two weeks restored both.')
        found = self.slots(stressed)['q']
        self.assertFalse(found and 'CUMS increased' in found['s'], found)
        cohort = paper('Weaker coupling between two deep regions in epilepsy with autism.',
                       'Results: We identified a cohort of 20 patients, including 11 with autism (eight males) and nine controls (four males), aged 5-21 '
                       'years, with comparable ages between the groups. Patients with autism had weaker coupling than controls (beta = -1.1, p < .05).')
        self.assertIn('weaker coupling', self.slots(cohort)['q']['s'])

    def test_animal_study_with_sham_animals(self):
        record = paper('Amygdala serotonin receptors and spatial memory deficits in parkinsonian rats.',
                       'Memory deficits are common in Parkinson disease. Here, we investigated receptors in the amygdala of male Sprague-Dawley rats. '
                       'A lesion induced memory deficits compared with sham rats. Local field potential recordings showed that the agonist increased gamma power in sham rats. '
                       'Taken together, the results show that these receptors shape the memory deficits.')
        slots = self.slots(record)
        self.assertEqual(slots['design'], 'Animal study: rats')
        self.assertEqual(slots['signal'], 'local field potentials')
        self.assertNothingWith(record, 'sham-controlled', 'randomised')

    def test_a_count_of_papers_is_not_a_systematic_review(self):
        record = paper('Research trends in hoarding before and after a pandemic: a bibliometric analysis of its molecular basis.',
                       'Hoarding is common. We conducted a brief bibliometric analysis of the topics of 2,400 papers with a mapping tool. '
                       'The term "dopamine" became more common than "serotonin" in the later years. '
                       'The findings of this study point to several topics for future work.',
                       pubtypes=['Journal Article', 'Systematic Review'])
        slots = self.slots(record)
        self.assertEqual(slots['design'], 'Bibliometric analysis')
        self.assertIsNone(slots['participants'])
        self.assertNothingWith(record, 'systematic review')

    def test_tissue_in_a_dish_is_not_an_animal_study(self):
        culture = paper('Repair of a dopamine pathway by grafted cells in an organotypic culture from the rat.',
                        'Cell grafts are a possible therapy. An explant holding the whole pathway was prepared from young rats. '
                        'Embryonic rat tissue was then placed in the explants. Results showed that fibres from the grafts grew along the full length of the bundle. '
                        'Such results show the use of this preparation for work on circuit repair.')
        self.assertIsNone(self.slots(culture)['design'])
        slices = paper('Long-term depression at interneuron inputs in mouse hippocampus.',
                       [('METHODS', 'Whole-cell recordings of interneurons in mouse hippocampal slices.'),
                        ('RESULTS', 'Repeated burst firing weakened inhibitory transmission.')])
        self.assertIsNone(self.slots(slices)['design'])
        whole_animal = paper('Loss of one granule protein eases tau pathology in mice.',
                             'Tau pathology spreads with age. Here, we investigated mice lacking the protein. Deficient mice showed less pathology and better memory. '
                             'Adding the agonist to organotypic slice cultures raised tau phosphorylation. Together, these results suggest a new target.')
        self.assertEqual(self.slots(whole_animal)['design'], 'Animal study: mice')

    def test_a_trial_that_says_it_had_no_sham_control(self):
        record = paper('Short versus long courses of direct current stimulation at home for low mood: a randomized controlled trial.',
                       [('BACKGROUND', 'Two home courses were compared: a short one, in which real stimulation for 2 weeks gave way to sham stimulation for 2 weeks, '
                                       'and a long one of 4 weeks of real stimulation.'),
                        ('METHODS', 'In this randomized controlled trial, adults with depression were assigned to the short or the long course.'),
                        ('RESULTS', 'Scores fell in both groups across the visits. '
                                    'The mood score changed with time (F = 30.2, p < 0.001), and the two courses did not differ (group by time, p = 0.61).'),
                        ('CONCLUSIONS', 'Mood improved after either course; because the trial had no sham control, the improvement cannot be put down to stimulation.')],
                       pubtypes=['Journal Article', 'Randomized Controlled Trial'])
        slots = self.slots(record)
        self.assertEqual(slots['design'], 'Randomised')
        self.assertEqual(slots['q']['k'], 'Result')
        self.assertTrue(slots['q']['s'].startswith('The mood score changed with time'))

    def test_a_named_method_put_to_use_is_not_a_methods_paper(self):
        policy = paper('Synthetic control method for judging road safety law: the example of a helmet rule.',
                       [('OBJECTIVE', 'We asked whether the helmet rule changed the number of head injuries.'),
                        ('METHODS', 'Yearly injury rates from 2001 to 2020 were set against a weighted mix of nearby regions that had no such rule.'),
                        ('RESULTS', 'After 2016, injuries rose by 8.1% compared to the synthetic control.'),
                        ('CONCLUSIONS', 'The rule had no measurable effect on head injuries.')])
        self.assertIsNone(self.slots(policy)['design'])
        history = paper('How brain stimulation became a method to study the unconscious (1880-1950).',
                        'In the 1940s, surgeons and analysts used stimulation to study memory. This article traces that work.')
        self.assertNotEqual(self.slots(history)['design'], 'Methods paper')
        real = paper('A Bayesian method for detecting ripple events in tetrode data.',
                     'Ripples are hard to detect. We present a method that scores each event by its likelihood. It found more events than a threshold did in simulated data.')
        self.assertEqual(self.slots(real)['design'], 'Methods paper')

    def test_looking_back_at_records_is_not_an_open_label_trial_or_a_series_of_one_group(self):
        chart = paper('ECT or intravenous ketamine for depressive episodes: outcomes compared in one hospital.',
                      [('METHODS', 'We looked back at the charts of patients given one of the two treatments openly and without randomization '
                                   '(a retrospective open-label comparison). The cohort included 152 inpatients and outpatients aged 18 to 70 years.'),
                       ('RESULTS', 'Taking everyone together, 44.1 % of patients had changed clinically by the end of treatment. '
                                   'Patients given ECT improved more than patients given ketamine (p < .05).'),
                       ('CONCLUSIONS', 'ECT had the stronger antidepressant effect.')])
        slots = self.slots(chart)
        self.assertEqual(slots['design'], 'Retrospective study')
        self.assertEqual(slots['participants'], '152 patients')
        self.assertNothingWith(chart, 'open label', 'inpatients', 'series')
        # The change in everyone pooled is not the finding of a study that compares two treatments.
        self.assertEqual(slots['q'], {'k': 'Result', 's': 'Patients given ECT improved more than patients given ketamine (p < .05).'})
        cohort = paper('Refined nursing around deep brain stimulation surgery in Parkinson disease.',
                       [('METHODS', 'In a retrospective cohort study at one centre, 90 patients who underwent deep brain stimulation were included. '
                                    'They had been nursed in the usual way (control group, n = 45) or by the refined scheme (n = 45).'),
                        ('RESULTS', 'Patients nursed by the refined scheme walked sooner than the control group (13.2 vs. 15.0 h).')])
        slots = self.slots(cohort)
        self.assertEqual(slots['design'], 'Retrospective study')
        self.assertEqual(slots['participants'], '90 patients')


    def test_reviews_of_every_kind(self):
        umbrella = paper('Transcranial magnetic stimulation and transcranial direct current stimulation in young people: '
                         'an umbrella review of meta-analyses of clinical trials.',
                         [('RESULTS', 'Of 700 records screened, five meta-analyses, including 41 clinical trials and 1,980 participants, met the inclusion criteria.')],
                         pubtypes=['Journal Article', 'Systematic Review', 'Meta-Analysis'])
        self.assertEqual(self.line(umbrella), 'Umbrella review | TMS and tDCS')
        chart = paper('Seizure length with two anaesthetics during electroconvulsive therapy: a brief retrospective report.',
                      [('METHODS', 'This retrospective chart review examined 60 patients treated with electroconvulsive therapy.'),
                       ('RESULTS', 'Seizures were longer with the first drug (35.1 vs. 23.9 s; P < 0.001).')])
        self.assertEqual(self.slots(chart)['design'], 'Retrospective series')
        glass = paper('Variational learning for the discovery of hard metallic glasses.',
                      'We develop a neural network for inverse design. Guided by it, we synthesize five alloys. All alloys reach high hardness.')
        self.assertNotEqual(self.slots(glass)['design'], 'Review')      # "we synthesize" is chemistry, not a review


# ---------------------------------------------------------------- participants

class Participants(Slots):

    def test_the_three_patients_not_the_comparison_group_and_not_the_tegmentum(self):
        record = paper(
            'Tracts behind successful DBS after failed capsulotomy.',
            [('BACKGROUND', 'For patients with treatment-resistant illness, capsulotomy and deep brain stimulation (DBS) are options. '
                            'Three patients underwent DBS that worked after a capsulotomy that had failed.'),
             ('METHODS', 'We used diffusion tractography in a comparison cohort (n=12) and in two of the three patients '
                         'to map the capsulotomy, the volume of tissue activated (VTA) and the tracts reached by the VTA only.'),
             ('FINDINGS', 'VTA regions had limited cortical but substantial subcortical connectivity.'),
             ('CONCLUSIONS', 'The tracts needed for successful DBS after failed capsulotomy were largely subcortical.')])
        slots = self.slots(record)
        self.assertEqual(slots['participants'], '3 patients')
        self.assertEqual(slots['intervention'], 'DBS after capsulotomy')
        self.assertNothingWith(record, 'tegmental', 12)

    def test_the_analysed_series_not_everyone_operated_and_not_an_arm(self):
        record = paper(
            'Short- and long-term outcomes of deep brain stimulation in cranial dystonia.',
            [('BACKGROUND', 'Deep brain stimulation (DBS) of the globus pallidus internus (GPi) and subthalamic nucleus (STN) can improve cranial dystonia.'),
             ('METHODS', 'We retrospectively analyzed 23 patients with outcomes at 3 months after bilateral DBS (16 GPi, 7 STN). '
                         'Safety was described in all 27 consecutive patients who had the operation.'),
             ('RESULTS', 'At 3 months, the movement score improved by 51.0% in the GPi group and 43.5% in the STN group.'),
             ('CONCLUSIONS', 'Both targets were associated with sustained improvement. The cohort was small and nonrandomized, so equivalence is not shown.')])
        slots = self.slots(record)
        self.assertEqual(slots['design'], 'Retrospective series')
        self.assertEqual(slots['participants'], '23 patients')
        self.assertEqual(slots['target'], 'globus pallidus internus and subthalamic nucleus')
        self.assertNothingWith(record, 27, 16, 'cohort', 'randomised')

    def test_tissue_fractions_are_not_people(self):
        record = paper('Compartment-resolved proteomics of the human insula in alcohol use disorder.',
                       'Here, we profiled fractions of insula samples from individuals with alcohol use disorder and unaffected people (N = 72 fractions from 24 individuals). '
                       'Splicing proteins were raised in the nuclear fraction. These results provide a map of the insula.')
        self.assertNothingWith(record, 72)

    def test_one_arm_or_one_group_is_not_the_whole_study(self):
        arm = paper('Gamma stimulation and self-referential processing in low mood: a double-blind, sham-controlled study.',
                    [('METHODS', 'In the active group, 33 participants received stimulation over the medial prefrontal cortex. In the sham group, 30 participants received sham stimulation.'),
                     ('RESULTS', 'Recall of positive traits was higher after active stimulation (p < 0.05).')])
        self.assertIsNone(self.slots(arm)['participants'])
        groups = paper('Disgust generalization and contamination concerns.',
                       [('METHODS', 'In this study, we recruited 25 people with strong fears of contamination and 28 people with weak ones.')])
        self.assertIsNone(self.slots(groups)['participants'])
        each = paper('Direct current stimulation and impulsivity: a randomized trial.',
                     [('METHODS', 'Participants were randomly put into four groups of 15 people each.')])
        self.assertIsNone(self.slots(each)['participants'])
        control = paper('Planning before and after treatment for depression.',
                        [('METHODS', 'In experiment 1, 90 patients were randomized to ketamine or saline. N = 80 participants with no diagnosis served as the control group.')])
        self.assertIsNone(self.slots(control)['participants'])

    def test_people_screened_are_not_people_studied(self):
        record = paper('Pallidal deep brain stimulation for severe tics: a randomised, double-blind, crossover trial.',
                       [('METHODS', 'After about 5\u00b75 months of open treatment, participants were randomly assigned to 2 weeks with stimulation on or off.'),
                        ('FINDINGS', 'Of 31 participants screened between 2020 and 2022, 20 underwent implantation. 19 participants completed the first phase. '
                                     'The mean tic score in 18 participants was 29\u00b70 (SD 12\u00b71) on stimulation versus 35\u00b72 (10\u00b73) off stimulation '
                                     '(mean reduction 6\u00b72 points [95% CI \u221211\u00b70 to \u22121\u00b74]; p=0\u00b7021).')],
                       pubtypes=['Journal Article', 'Randomized Controlled Trial'])
        slots = self.slots(record)
        self.assertEqual(slots['design'], 'Randomised, double-blind, crossover')
        self.assertEqual(slots['participants'], '20 participants')
        # Middle dots and the true minus sign stay in the quotation exactly as the abstract has them.
        self.assertEqual(slots['q']['k'], 'Result')
        self.assertIn('29\u00b70 (SD 12\u00b71)', slots['q']['s'])
        self.assertIn('\u221211\u00b70', slots['q']['s'])
        self.assertIn(slots['q']['s'], whole_abstract(record))
        evaluated = paper('Long term outcome of surgery for posterior cortex epilepsy.',
                          [('METHODS', 'This retrospective study reviewed surgical patients.'),
                           ('RESULTS', 'Of 2900 patients evaluated for epilepsy, 150 underwent surgery; 141 with follow-up were included.')])
        self.assertNothingWith(evaluated, '2,900', 2900)
        superset = paper('Outcomes of epilepsy surgery in children.',
                         [('RESULTS', 'A total of 310 patients were evaluated through the programme. Of these, 140 underwent surgery.')])
        self.assertIsNone(self.slots(superset)['participants'])

    def test_the_group_a_sample_was_drawn_from_is_not_the_sample(self):
        parent = paper('Magnetic source imaging adds to the localization of the seizure focus.',
                       [('METHODS', 'Among 108 patients who had joined a wider imaging project, we analysed the ones who went on to surgery.'),
                        ('RESULTS', 'Source imaging found further regions beyond MRI in 51.2% of patients.')])
        self.assertIsNone(self.slots(parent)['participants'])
        admitted = paper('Electroconvulsive therapy early in a first manic episode: a chart review from one hospital.',
                         [('METHODS', 'Charts were reviewed retrospectively. Of 220 patients admitted with a first episode, 84 (38%) received ECT; '
                                      'the 66 whose records were complete form the sample.'),
                          ('RESULTS', 'ECT began a mean of 9.1 days after admission, most often because of aggression (64.2%). Response was seen in 89.4%.'),
                          ('DISCUSSION', 'ECT was often given early and was followed by high response rates.')])
        slots = self.slots(admitted)
        self.assertNothingWith(admitted, 220)
        # Neither sentence of the results is one the rules can tell is the headline, so the conclusion is shown.
        self.assertEqual(slots['q'], {'k': 'Authors conclude', 's': 'ECT was often given early and was followed by high response rates.'})


    def test_patients_and_controls(self):
        both = paper('Motivation and anhedonia in schizophrenia.',
                     [('METHODS', 'Fifty-eight patients with schizophrenia and 60 healthy participants took part.')])
        self.assertEqual(self.slots(both)['participants'], '58 patients, 60 controls')
        whole = paper('Connectivity of the cingulate in insomnia with low mood.',
                      [('METHODS', 'This study enrolled 180 participants: 60 patients without depression, 62 patients with depression, and 58 good sleep controls.')])
        self.assertEqual(self.slots(whole)['participants'], '180 participants')
        inside = paper('Thalamic states in stimulant use.',
                       [('METHODS', 'The first analyses used resting data from 110 participants (50 healthy controls, 60 patients).')])
        self.assertEqual(self.slots(inside)['participants'], '110 participants')
        part = paper('Views of home stimulation in bipolar depression.',
                     [('METHODS', 'Participants were 31 (22 women) with bipolar disorder in a current episode.')])
        self.assertNothingWith(part, 22)

    def test_counts_in_a_meta_analysis(self):
        pooled = paper('Transcranial magnetic stimulation and craving in substance use disorder: a three-level meta-analysis and systematic review.',
                       [('RESULTS', 'Twenty-two randomized controlled trials (40 effect sizes; 1180 participants) met the inclusion criteria. '
                                    'Study quality was good on the PEDro scale (mean 8.0). '
                                    'Stimulation significantly reduced craving (g = -0.44, 95% CI -0.65 to -0.23; p < 0.001).')],
                       pubtypes=['Journal Article', 'Review'])
        out = facts.card_facts(pooled)
        self.assertEqual(out['facts'], ['Meta-analysis, 22 randomised trials', '1,180 participants', 'TMS'])
        self.assertEqual(out['q'], {'k': 'Result', 's': 'Stimulation significantly reduced craving (g = -0.44, 95% CI -0.65 to -0.23; p < 0.001).'})
        screened = paper('Sleep after deep brain stimulation in psychiatry: a systematic review.',
                         [('RESULTS', 'A total of 2950 studies were screened, and 210 met inclusion criteria.')], pubtypes=['Journal Article', 'Systematic Review'])
        self.assertEqual(self.slots(screened)['design'], 'Systematic review')
        two = paper('Direct current stimulation and posture in older people: a systematic review and meta-analysis.',
                    [('RESULTS', 'In all, 21 studies entered the review, of which 15 went into the meta-analysis.')],
                    pubtypes=['Journal Article', 'Meta-Analysis'])
        self.assertEqual(self.slots(two)['design'], 'Meta-analysis')
        mixed = paper('Treatments for explosive disorder: a review and meta-analysis.',
                      [('RESULTS', 'We included 11 RCTs and 9 case studies.')], pubtypes=['Journal Article', 'Meta-Analysis'])
        self.assertEqual(self.slots(mixed)['design'], 'Meta-analysis')

    def test_retracted_and_replaced_papers_give_no_number_and_no_sentence(self):
        abstract = [('DESIGN, SETTING, AND PARTICIPANTS', 'In a double-blind randomized trial with a sham arm, 14 patients were randomized to active (n = 7) or sham (n = 7) radiosurgery.'),
                    ('RESULTS', 'Four of 7 patients in the active arm responded at 12 months and none of the 7 in the sham arm (P = .03).')]
        replaced = paper('Gamma ventral capsulotomy for a compulsive disorder: a randomized clinical trial.', abstract,
                         pubtypes=['Journal Article', 'Randomized Controlled Trial'],
                         notices=[{'type': 'RetractedandRepublishedIn', 'source': 'J Invented. 2015 Dec;72(12):1258. doi: 10.5555/x.', 'pmid': '99000002'}])
        out = facts.card_facts(replaced)
        self.assertEqual(out['flag'], 'Replaced: retracted and republished')
        self.assertIsNone(out['q'])
        self.assertFalse(any(char.isdigit() for char in ' '.join(out['facts'])), out['facts'])
        retracted = paper('A protein assembly in the brain impairs memory.', 'We found that old mice forgot faster when a 40-kDa assembly built up (p < 0.01).',
                          pubtypes=['Journal Article', 'Retracted Publication'])
        out = facts.card_facts(retracted)
        self.assertEqual(out['flag'], 'Retracted')
        self.assertIsNone(out['q'])


# ---------------------------------------------------------------- intervention, target, signal

class Doing(Slots):

    def test_abbreviations_follow_the_paper(self):
        blood = paper('DBS sampling for newborn screening of a metabolic disorder.',
                      [('METHODS', 'Dried blood spot (DBS) samples from 200 newborns were analysed. DBS cards were stored at room temperature.')])
        self.assertIsNone(self.slots(blood)['intervention'])
        potentials = paper('ERP markers of error monitoring in compulsive washing.',
                           [('METHODS', 'Event-related potentials (ERP) were recorded from 40 participants during a flanker task. ERP amplitudes were compared.')])
        slots = self.slots(potentials)
        self.assertEqual(slots['intervention'], 'flanker task')
        self.assertEqual(slots['signal'], 'event-related potentials')
        tissue = paper('Programming after DBS: the VTA and outcome.',
                       [('METHODS', 'The volume of tissue activated (VTA) was modelled in 30 patients with deep brain stimulation (DBS). Stimulation of the VTA border predicted outcome.')])
        self.assertIsNone(self.slots(tissue)['target'])

    def test_an_intervention_must_be_in_the_title(self):
        record = paper('Levodopa infusion in Parkinson disease with a deletion syndrome: a case series.',
                       [('CASES', 'We report 2 patients. Deep brain stimulation (DBS) was considered in both. DBS was declined by one patient.')],
                       pubtypes=['Case Reports', 'Journal Article'])
        slots = self.slots(record)
        self.assertEqual(slots['design'], 'Case series')
        self.assertIsNone(slots['intervention'])

    def test_targets(self):
        mockup = paper('Laser anterior capsulotomy for a compulsive disorder: outcomes in 47 patients.',
                       [('METHODS', 'Forty-seven consecutive patients had laser anterior capsulotomy on both sides.'),
                        ('RESULTS', 'The mean symptom score decreased from 32.0 to 21.9 at 3 months.')])
        self.assertEqual(facts.card_facts(mockup), {
            'facts': ['Consecutive series', '47 patients', 'laser capsulotomy', 'anterior limb of internal capsule'],
            'q': {'k': 'Result', 's': 'The mean symptom score decreased from 32.0 to 21.9 at 3 months.'}, 'flag': None})
        pathway = paper('Transcranial direct current stimulation relieves low mood by activating a cingulate circuit.',
                        [('RESULTS', 'Switching on the ACC-ZI pathway with chemogenetics eased despair-like behavior. The anterior cingulate cortex (ACC) was more active.')])
        self.assertIsNone(self.slots(pathway)['target'])
        unknown = paper('Two cortical targets for chronic pain: a parametric evaluation of rTMS.',
                        [('METHODS', 'Twenty-four people were randomized to 10 Hz rTMS to the left DLPFC (110% of threshold) or left QZ (90% of threshold).')])
        self.assertIsNone(self.slots(unknown)['target'])
        trial_name = paper('Safety of intracranial neuromodulation for epilepsy in children.',
                           [('RESULTS', 'In comparison with established rates in the DBS SANTE [Stimulation of the Anterior Nucleus of the Thalamus for Epilepsy] trial, rates were low.')])
        self.assertIsNone(self.slots(trial_name)['target'])

    def test_a_protocol_of_two_patterns_is_not_named_by_one(self):
        record = paper('A composite pattern of TMS for first and recurrent episodes of depression.',
                       'Background: We tested a protocol that joins two kinds of transcranial magnetic stimulation (TMS): intermittent theta burst stimulation (iTBS) '
                       'on the left and slow TMS at 1 Hz on the right. Methods: Forty adults had 10 sessions; iTBS came first in each session. '
                       'Conclusions: The joined protocol was followed by fewer symptoms in both groups; iTBS alone was not tested.')
        self.assertEqual(self.slots(record)['intervention'], 'TMS')

    def test_resting_connectivity_is_not_fmri_unless_the_paper_says_so(self):
        unsaid = paper('Four sessions of theta burst stimulation in one day for smokers: a pilot study.',
                       [('METHODS', 'Resting-state functional connectivity was measured before the first session and again after the last.'),
                        ('RESULTS', 'Coupling of the seed with a parietal cluster rose more after real than after sham stimulation (p < 0.001).')])
        self.assertIsNone(self.slots(unsaid)['signal'])
        said = paper('Thalamic connectivity in insomnia.',
                     [('METHODS', 'Resting-state fMRI data were acquired from 60 patients.')])
        self.assertEqual(self.slots(said)['signal'], 'resting fMRI')
        two = paper('Stereo-EEG versus subdural EEG before epilepsy surgery: twenty years at one centre.',
                    [('METHODS', 'We retrospectively assessed patients who had either kind of recording.')])
        self.assertEqual(self.slots(two)['signal'], 'stereo-EEG and subdural EEG')


    def test_a_signal_must_have_been_recorded(self):
        survey = paper('Early career in epilepsy care: a national survey.',
                       [('RESULTS', 'The survey had 52 replies. Most wanted courses with hands-on EEG (79 %) and neuroimaging (74 %).')])
        self.assertIsNone(self.slots(survey)['signal'])
        recorded = paper('Thought suppression and frontal synchrony.',
                         [('METHODS', 'EEG was recorded from 44 participants while they tried to suppress a thought.')])
        slots = self.slots(recorded)
        self.assertEqual(slots['signal'], 'EEG')
        self.assertEqual(slots['participants'], '44 participants')


# ---------------------------------------------------------------- the sentence

class Sentence(Slots):

    def test_sentences_are_split_with_care(self):
        text = ('Scores fell by 5.5 points (p = .03) in the active arm vs. 2.1 in the sham arm. '
                'Some measures (e.g. sleep; see Fig. 2) did not change. rTMS was well tolerated. '
                'Response was seen in 3 of 8 patients (i.e. 37.5%). The effect lasted 12 weeks.')
        plain = facts.plain(text)
        sentences = [plain[a:b] for a, b in facts.split_sentences(plain)]
        self.assertEqual(sentences, ['Scores fell by 5.5 points (p = .03) in the active arm vs. 2.1 in the sham arm.',
                                     'Some measures (e.g. sleep; see Fig. 2) did not change.',
                                     'rTMS was well tolerated.',
                                     'Response was seen in 3 of 8 patients (i.e. 37.5%).',
                                     'The effect lasted 12 weeks.'])
        inside = 'Symptoms fell after treatment (first scale: t = 10.8, d = 1.3. Second scale: t = 8.5, d = 1.0). Sleep improved.'
        self.assertEqual(len(facts.split_sentences(facts.plain(inside))), 2)

    def test_plain_keeps_every_position(self):
        text = 'Mean 27\u00b74 (SD 11\u00b73); 95% CI \u22129\u00b76 to \u22120\u00b75\u2009points\u00a0overall \u2013 a \u201csmall\u201d change.'
        plain = facts.plain(text)
        self.assertEqual(len(plain), len(text))
        self.assertIn('27.4 (SD 11.3); 95% CI -9.6 to -0.5 points overall - a "small" change.', plain)

    def test_number_words(self):
        self.assertEqual(facts.to_number('Forty-seven'), 47)
        self.assertEqual(facts.to_number('one hundred and twenty'), 120)
        self.assertEqual(facts.to_number('1,271'), 1271)
        self.assertEqual(facts.to_number('Twenty seven'), 27)
        self.assertIsNone(facts.to_number('several'))

    def test_tex_and_broken_markup_are_never_quoted(self):
        tex = paper('Fast patient-specific optimization of deep brain stimulation parameters with 8-contact leads.',
                    'Programming of deep brain stimulation (DBS) is slow. We present a practical optimization pipeline for DBS programming. '
                    'A discrete search screens contact pairs (90 patterns per side; $90 \\times 90=8,100$ combinations), which reduced run time by 40%. '
                    'In a representative case, the search completed within about one hour.')
        out = facts.card_facts(tex)
        self.assertEqual(out['facts'], ['Methods paper', 'DBS programming'])
        self.assertIsNone(out['q'])
        broken = paper('Stimulation and cortisol in low mood.',
                       [('RESULTS', 'Cortisol was not significantly lower after stimulation ( b = - 0.38 , 95% CI: - 1.05 , 0.29 ; p = 0.27 ).')])
        self.assertIsNone(facts.card_facts(broken)['q'])
        glued = paper('Caregiver views of home stimulation.',
                      'We surveyed caregivers. Ratings assessed confidence and burden.ResultsCaregivers showed high confidence in the procedures (85-100% across tasks).')
        self.assertIsNone(facts.card_facts(glued)['q'])

    def test_what_is_not_a_main_finding(self):
        record = paper('Accelerated stimulation for depression in a clinical sample.',
                       [('METHODS', 'A total of 96 patients treated with repetitive stimulation were included. A fall of 50% in the score counted as response.'),
                        ('RESULTS', 'Mean age was 41.2 years and 61% were women. Scores were similar between sites at baseline (p = 0.71). '
                                    'Power to detect a difference of 5 points was above 80%. '
                                    'Three patients (2.9%) reported a serious adverse event. '
                                    'The depression score decreased from 31.4 to 22.8 after treatment (p < 0.001). '
                                    'These effects were larger in women (p = 0.04).'),
                        ('CONCLUSIONS', 'Further research is needed. Stimulation reduced symptoms in routine care.')])
        slots = self.slots(record)
        self.assertEqual(slots['participants'], '96 patients')
        self.assertEqual(slots['q'], {'k': 'Result', 's': 'The depression score decreased from 31.4 to 22.8 after treatment (p < 0.001).'})
        methods = paper('Photobiomodulation in a mouse model of alcohol exposure.',
                        'Alcohol harms cognition. In this study, we aimed to test laser irradiation in mice. '
                        'Heavy drinking was induced in mice by gavage for 5 weeks at a dose of 4 g/kg/day. '
                        'These findings indicate that the impairment can be rescued by irradiation.')
        self.assertEqual(self.slots(methods)['q']['k'], 'Authors conclude')

    def test_a_lesser_finding_never_stands_in_for_the_main_one(self):
        long_finding = ('The patient group showed decreased connectivity between the first region and ' +
                        ', '.join('region %d' % number for number in range(1, 40)) +
                        ' compared with the control group (all p < 0.001).')
        record = paper('Cingulate subregions in somatic depression: a resting-state fMRI study.',
                       [('RESULTS', long_finding + ' The correlation with age was positive (r = 0.21, p = 0.04).'),
                        ('CONCLUSIONS', 'Patients show altered connectivity of the cingulate.')])
        self.assertGreater(len(long_finding.split()), 60)
        self.assertEqual(self.slots(record)['q'], {'k': 'Authors conclude', 's': 'Patients show altered connectivity of the cingulate.'})

    def test_a_sentence_that_leans_on_the_one_before_is_not_quoted_as_a_result(self):
        record = paper('Opioid receptor labelling in the habenula of two species.',
                       'We mapped receptor labelling in rat and mouse habenula. Labelling was found in many cells of the rat. '
                       'These shares were greater in mouse: 55 \u00b1 2% and 30 \u00b1 3%. '
                       'Together, these findings indicate species differences in receptor expression.')
        self.assertEqual(self.slots(record)['q']['k'], 'Authors conclude')

    def test_labels_written_inside_the_text(self):
        record = paper('Nail biting in a compulsive disorder: prevalence and features.',
                       'Introduction: Nail biting is common. Methods: In this cross-sectional investigation, patients were assessed at one clinic. '
                       'Results: Our sample consisted of 540 individuals; nail biting was found in 45, a prevalence of 8.3% (95% CI: 6.1-11.0%). '
                       'Discussion: Nail biting is a fairly common problem in these patients.')
        slots = self.slots(record)
        self.assertEqual(slots['design'], 'Cross-sectional')
        self.assertEqual(slots['participants'], '540 individuals')
        self.assertEqual(slots['q']['k'], 'Result')
        self.assertTrue(slots['q']['s'].startswith('Our sample consisted of 540 individuals'))
        glued = paper('Receptor availability and working memory in stimulant use.',
                      'Background: Dopamine markers relate to memory.Methods: Adults completed a memory test and a scan.'
                      'Results: Performance was positively related to receptor availability (\u03b2 = 0.43, p < .013).'
                      'Conclusion: The findings suggest a deficit in cortical signaling. Strategies to raise D2/3 signaling may improve treatment response.')
        slots = self.slots(glued)
        self.assertNotEqual(slots['q']['s'], 'Strategies to raise D2/3 signaling may improve treatment response.')

    def test_authors_conclude(self):
        wish = paper('Hyperventilation and seizure length: a meta-analysis of randomized trials.',
                     [('CONCLUSION', 'Further research is needed to confirm these findings.')], pubtypes=['Journal Article', 'Meta-Analysis'])
        self.assertIsNone(facts.card_facts(wish)['q'])
        aim = paper('Shock therapy and energy metabolism in young mice.',
                    [('CONCLUSION', 'This study systematically explored how the treatment relieves low mood. The results indicate that the treatment restores energy metabolism.')])
        self.assertEqual(self.slots(aim)['q'], {'k': 'Authors conclude', 's': 'The results indicate that the treatment restores energy metabolism.'})
        finding = paper('Resting networks and cognitive flexibility.',
                        'Flexibility is a core function. Here, resting recordings from 128 participants were analyzed. '
                        'Results show that delta connectivity was associated with task performance. '
                        'Together, these findings indicate that resting networks support flexibility.')
        self.assertEqual(self.slots(finding)['q'], {'k': 'Authors conclude', 's': 'Together, these findings indicate that resting networks support flexibility.'})

    def test_every_quotation_is_in_its_abstract_word_for_word(self):
        records = [
            paper('A trial.', [('RESULTS', 'Scores fell from 30.1 to 20.2 (p = 0.01) in the active group\u00a0only.')]),
            paper('B study.', 'We studied 40 adults. We found that accuracy increased by 12% (p = 0.02). These results suggest a benefit.'),
        ]
        for record in records:
            q = facts.card_facts(record)['q']
            self.assertIsNotNone(q)
            self.assertIn(q['s'], whole_abstract(record))
            self.assertLessEqual(len(q['s'].split()), 60)


# ---------------------------------------------------------------- which finding is the headline

class Headline(Slots):
    """A "Result" is the finding the study was built to show. Each paper here once had a lesser
    finding quoted in its place."""

    def result(self, record):
        q = self.slots(record)['q']
        self.assertIsNotNone(q)
        self.assertIn(q['s'], whole_abstract(record))
        return q

    def test_one_arm_alone_is_not_the_comparison(self):
        results = ('Of the 60 participants randomized, 52 completed the trial. '
                   'In the active group (n = 24), 9 participants (38%) reached one goal and 6 (25%) reached two. '
                   'In the sham group (n = 28), 3 participants (11%) reached one goal and 2 (7%) reached two. ')
        comparison = 'Participants in the active group were more likely to reach more goals than those in the sham group (OR = 3.10, 95% CI 1.08 to 8.90, p = .03).'

        def trial(last):
            return paper('Personal goals after transcranial direct current stimulation in adults with attention problems: a randomized sham-controlled trial.',
                         [('METHOD', 'We analyzed a randomized, double-blind, sham-controlled trial of tDCS.'),
                          ('RESULTS', results + last),
                          ('CONCLUSION', 'This study showed that tDCS can help adults reach personal goals.')],
                         pubtypes=['Journal Article', 'Randomized Controlled Trial'])
        self.assertEqual(self.result(trial(comparison)), {'k': 'Result', 's': comparison})
        # With a stray bracket the comparison cannot be quoted, and the sham arm alone must not stand in.
        broken = comparison.replace('p = .03).', 'p = .03]).')
        self.assertEqual(self.result(trial(broken))['k'], 'Authors conclude')

    def test_the_groups_before_treatment_are_not_a_finding(self):
        record = paper('Repetitive transcranial magnetic stimulation in chronic insomnia: a near-infrared spectroscopy study.',
                       [('METHODS', 'A total of 64 participants were enrolled, including 32 healthy controls (HCs) and 32 patients. Patients received two weeks of 1 Hz rTMS.'),
                        ('RESULTS', 'HCs had lower sleep and anxiety scores than patients (p < 0.05). '
                                    'During the task, oxygenated haemoglobin was higher in HCs than in patients (p < 0.05). '
                                    'After the course of rTMS, activation in patients was greater than before it.'),
                        ('CONCLUSION', 'Near-infrared spectroscopy may be of use in screening for insomnia.')])
        self.assertEqual(self.result(record)['k'], 'Authors conclude')
        baseline = paper('Stimulation for low mood: a randomized sham-controlled trial.',
                         [('RESULTS', 'At baseline, the active group had higher scores than the sham group did (p = 0.04). '
                                      'At week 6 the active group had a greater fall in scores than the sham group (difference 4.1 points, p = 0.01).')],
                         pubtypes=['Journal Article', 'Randomized Controlled Trial'])
        self.assertTrue(self.result(baseline)['s'].startswith('At week 6'))

    def test_a_correlation_is_not_the_finding_of_a_study_with_groups(self):
        crossover = paper('Brain metabolites after light delivered through the skull in depression: a randomized cross-over study with a sham session.',
                          'Background: Light may change brain metabolism. Methods: Thirty adults took part in a randomized cross-over study with three doses of light and a sham session. '
                          'Results: One metabolite rose (7.41 \u00b1 0.80 to 8.02 \u00b1 1.01 mmol/L); however, these changes did not differ between the doses and sham. '
                          'Choline correlated with mood scores (r = 0.57, p = 0.02). '
                          'Conclusions: Nothing here points to an effect that is specific to light.')
        self.assertTrue(self.result(crossover)['s'].startswith('One metabolite rose'))
        imaging = paper('Brain networks after electroconvulsive therapy or drug treatment for mood disorders: an exploratory comparison.',
                        'Electroconvulsive therapy (ECT) changes brain networks. This study investigated connectivity in patients after ECT (n = 30) compared to patients on drugs (n = 33). '
                        'Patients treated with ECT had hyper-connectivity inside the left network compared to those on drugs (p-corrected<0.02). '
                        'Symptoms correlated with connectivity of the right network (p-corrected<0.04). '
                        'Our findings highlight differences in connectivity between the two groups.')
        self.assertTrue(self.result(imaging)['s'].startswith('Patients treated with ECT had hyper-connectivity'))

    def test_a_lesser_result_when_the_headline_has_no_number(self):
        exercise = paper('Three exercise programmes and inhibitory control in students who overuse the internet.',
                         [('METHODS', 'Students took part in 8-week programmes of cycling, swimming or basketball.'),
                          ('RESULTS', 'Cycling improved inhibitory control more than the other programmes. '
                                      'For interference control, basketball brought an improvement (d = -0.66, p = 0.006) but did less for response inhibition.'),
                          ('CONCLUSION', 'The programmes differ in their effects, and cycling does most.')])
        self.assertEqual(self.result(exercise), {'k': 'Authors conclude', 's': 'The programmes differ in their effects, and cycling does most.'})
        genes = paper('A cortical projection to the midbrain regulates isolation-potentiated drug seeking in mice.',
                      'Early adversity raises the risk of addiction. Here, we found that isolation worsened drug-induced dysfunction in projection neurons. '
                      'Activating the projection reduced drug seeking. '
                      'Isolation and the drug together changed genes of the cell cycle, with Abc3 and Abc7 (maintenance proteins 3/7) as hubs. '
                      'Our study suggests that relapse after isolation is tied to changes in this projection.')
        self.assertEqual(self.result(genes)['k'], 'Authors conclude')
        subgroup = paper('Risk factors for bleeding during monitoring with subdural electrodes.',
                         'Bleeding is a frequent complication. We studied consecutive patients who had electrodes implanted, looking back at their records. '
                         'A total of 70 patients were included in the analysis. '
                         'The haematoma increased over time in 6 of 10 patients who did not undergo evacuation. '
                         'These results suggest that close observation is needed.')
        q = self.slots(subgroup)['q']
        self.assertTrue(q is None or q['k'] == 'Authors conclude', q)

    def test_the_comparison_the_trial_was_run_for(self):
        three_arms = paper('Neurofeedback added to medication for compulsive symptoms: a randomized controlled trial.',
                           'Many patients respond poorly. We conducted a single-blind trial. Forty-two patients were randomly assigned to neurofeedback with medication, '
                           'placebo feedback with medication, or medication alone. Total scores fell across the whole sample (p < 0.01). '
                           'Scores fell further with neurofeedback than in either of the other two groups (p < 0.05). '
                           'The placebo and control groups did not differ (p > 0.05). '
                           'Taken together, the trial suggests that neurofeedback adds to medication.',
                           pubtypes=['Journal Article', 'Randomized Controlled Trial'])
        self.assertTrue(self.result(three_arms)['s'].startswith('Scores fell further with neurofeedback'))
        primary = paper('Navigated transcranial magnetic stimulation added to residential therapy: a randomized clinical trial.',
                        [('MAIN OUTCOMES AND MEASURES', 'The primary outcome was change in the PCL-5 score between baseline and end of treatment.'),
                         ('RESULTS', 'Symptoms eased in both arms. '
                                     'When treatment ended, the PCL-5 score had fallen further with active than with sham TMS (difference -5.80; 95% CI, -11.50 to -0.10; P = .02). '
                                     'One month later, reliable change on the depression scale was more common with active than with sham TMS (81% vs 57%; P = .03).')],
                        pubtypes=['Journal Article', 'Randomized Controlled Trial'])
        self.assertTrue(self.result(primary)['s'].startswith('When treatment ended'))
        null_second = paper('Two pulse widths in electroconvulsive therapy: a randomized trial.',
                            [('METHODS', 'Forty patients were randomized to a narrow or a wide pulse.'),
                             ('RESULTS', 'The seizure threshold was lower in the narrow-pulse group than in the wide-pulse group. '
                                         'There were no differences between the groups in clinical improvement.'),
                             ('CONCLUSIONS', 'The narrow pulse induces seizures with less charge.')],
                            pubtypes=['Journal Article', 'Randomized Controlled Trial'])
        # The null has no number and is not the first comparison reported: the conclusion says more.
        self.assertEqual(self.result(null_second), {'k': 'Authors conclude', 's': 'The narrow pulse induces seizures with less charge.'})
        also = paper('A rhythm exercise programme and impulsivity in children: a randomized trial.',
                     [('METHODS', 'Sixty children were randomly assigned to the programme or to usual care.'),
                      ('RESULTS', 'Improvements were found in the programme group in all response measures (P<0.001). '
                                  'Reaction times also differed between the groups (P<0.001).'),
                      ('CONCLUSION', 'The programme may reduce impulsivity in children with attention problems.')],
                     pubtypes=['Journal Article', 'Randomized Controlled Trial'])
        self.assertEqual(self.result(also)['k'], 'Authors conclude')

    def test_what_the_title_says_the_paper_is_about(self):
        moderator = paper('Influence of temperament on the outcome of theta burst stimulation for depression.',
                          'Introduction: Not everyone benefits. Methods: Sixty patients treated with theta burst stimulation filled in a temperament inventory. '
                          'Results: Symptoms were lower after treatment (t(59) = 10.1, p < 0.001, d = 1.30). '
                          'Two temperament scales predicted the change, explaining about 15% of the variance (R2 = 0.150, p = 0.008). '
                          'Conclusions: Temperament had a modest part in the outcome.')
        self.assertTrue(self.result(moderator)['s'].startswith('Two temperament scales predicted'))
        relation = paper('Deposits in the retina are linked to brain lesions in a childhood disease.',
                         'Markers of early disease are few. We studied 50 children with the disease and 30 controls in a cross-sectional design. '
                         'Deposit counts were higher in patients than in controls. '
                         'A higher deposit index correlated with greater lesion volume (r = 0.36, P = 0.008). '
                         'Deposits are a promising marker of severity.')
        self.assertTrue(self.result(relation)['s'].startswith('A higher deposit index correlated'))
        not_a_relation = paper('Widespread tyre chemicals in road-related dust across a high plateau.',
                               'Traffic is growing. This study presented the first survey of tyre chemicals in road dust. '
                               'Analysis of 40 chemicals revealed widespread contamination, with high concentrations in road dust (median: 2100.5 ng/g). '
                               'Remarkably, one chemical was significantly higher (p < 0.05) in mountain dust (190.2 ng/g) compared to urban dust (26.1 ng/g). '
                               'The findings underscore tyre chemicals as important pollutants.')
        self.assertTrue(self.result(not_a_relation)['s'].startswith('Analysis of 40 chemicals'))

    def test_only_the_first_finding_of_a_study_without_groups(self):
        sites = paper('Effects of intracranial stimulation on local blood flow responses in humans.',
                      [('RESULTS', 'Clear responses were significant at thalamic sites (105 \u00b1 12 %) but absent in white matter (48 \u00b1 13 %). '
                                   'Across 40 recorded units, 14 (35 %) were locked to the cardiac cycle, but locking did not change after stimulation.'),
                       ('CONCLUSION', 'Stimulation changes local blood flow in a region-specific way.')])
        self.assertEqual(self.result(sites)['k'], 'Authors conclude')
        during = paper('Neural face recognition is modulated within one session of transcranial direct current stimulation.',
                       'The effects of stimulation on cognition are unclear. Here we evaluated them with a neural marker of face recognition in 18 participants. '
                       'Stimulation was applied between two sham periods. '
                       'The marker was reduced by 27% during stimulation. After stimulation, a 60% increase compared to the level during stimulation was observed. '
                       'Overall, these observations demonstrate a selective effect of one session.')
        q = self.result(during)
        self.assertNotIn('60% increase', q['s'])
        leaning = paper('Opioid receptor labelling across the habenula of two species.',
                        'We mapped receptor labelling in rat and mouse. In rat, 38 \u00b1 3% of medial cells were labelled. '
                        'These proportions were greater in mouse: 56 \u00b1 2%. Labelling per cell was greater in medial than lateral parts (p < 0.0001). '
                        'These results indicate that both parts may contribute.')
        q = self.slots(leaning)['q']
        self.assertTrue(q is None or not q['s'].startswith('Labelling per cell'), q)

    def test_reviews_show_what_they_pooled_or_what_they_conclude(self):
        unpooled = paper('Medicines and supplements for mild low mood: a systematic review and meta-analysis.',
                         [('RESULTS', 'Eight trials with 1040 participants met the criteria. One herb was tested in two trials against a standard drug. '
                                      'When these were pooled, response was no more likely with either of the two treatments (RR = 0.97, 95% CI: 0.79-1.19). '
                                      'Two supplements improved symptoms compared to placebo.'),
                          ('CONCLUSION', 'This review shows that some supplements are options for milder depression.')],
                         pubtypes=['Journal Article', 'Meta-Analysis'])
        self.assertEqual(self.result(unpooled)['k'], 'Authors conclude')
        counted = paper('Relapse prevention after electroconvulsive therapy: a systematic review.',
                        [('RESULTS', 'A total of 26 studies were included. In 9 studies lithium went with fewer relapses, more often than any other drug.'),
                         ('CONCLUSIONS', 'Lithium and continuation treatment showed the strongest evidence.')],
                        pubtypes=['Journal Article', 'Systematic Review'])
        self.assertEqual(self.result(counted), {'k': 'Authors conclude', 's': 'Lithium and continuation treatment showed the strongest evidence.'})


# ---------------------------------------------------------------- the flag, and odd input

class FlagAndInput(Slots):

    def test_the_first_flag_that_applies(self):
        erratum = {'type': 'ErratumIn', 'source': 'J Invented. 2023 Aug 12;402(10401):528. doi: 10.5555/y.', 'pmid': '99000003'}
        corrected = paper('A trial of stimulation.', [('RESULTS', 'Scores fell (p = 0.01).')], notices=[erratum], preprint=True)
        self.assertEqual(facts.card_facts(corrected)['flag'], 'Corrected: notice in J Invented. 2023 Aug 12;402(10401):528')
        preprint = paper('A study.', 'We studied mice.', pubtypes=['Journal Article', 'Preprint'])
        self.assertEqual(facts.card_facts(preprint)['flag'], 'Preprint')
        server = paper('A study.', 'We studied mice.', source='medrxiv')
        self.assertEqual(facts.card_facts(server)['flag'], 'Preprint')
        both = paper('A trial.', 'We studied mice.', notices=[erratum, {'type': 'RetractionIn', 'source': 'J Invented. 2024.', 'pmid': '99000004'}])
        self.assertEqual(facts.card_facts(both)['flag'], 'Retracted')
        comment = paper('A trial.', 'We studied mice.', notices=[{'type': 'CommentIn', 'source': 'J Invented. 2024.', 'pmid': '99000005'}])
        self.assertIsNone(facts.card_facts(comment)['flag'])

    def test_odd_input_gives_blanks_not_errors(self):
        empty = {'facts': [], 'q': None, 'flag': None}
        self.assertEqual(facts.card_facts({}), empty)
        self.assertEqual(facts.card_facts({'title': None, 'abstract': None, 'pubtypes': None, 'notices': None}), empty)
        self.assertEqual(facts.card_facts({'title': 'A title', 'abstract': [None, 7, {'label': None, 'text': None}]}), empty)
        self.assertEqual(facts.card_facts({'title': 'A <i>title</i> &amp; more', 'abstract': ''}), empty)
        # A failure inside the rules still reports a retraction.
        self.assertEqual(facts.card_facts({'title': ['not', 'text'], 'abstract': object(), 'pubtypes': ['Retracted Publication']})['flag'], 'Retracted')

    def test_an_abstract_in_one_string_with_tags(self):
        record = {'title': 'Stimulation of the <i>nucleus accumbens</i> in 12 patients.', 'pubtypes': [], 'source': 'crossref',
                  'abstract': '<jats:p>We treated 12 patients. Craving fell from 8.1 to <jats:italic>3.2</jats:italic> (p = 0.01). '
                              'These results suggest a lasting benefit.</jats:p>'}
        out = facts.card_facts(record)
        self.assertEqual(out['facts'][0], '12 patients')
        # The finding had a tag inside it, so it is not quoted: nothing is shown that is not in the text as stored.
        if out['q']:
            self.assertIn(out['q']['s'], record['abstract'])

    def test_fetched_text_is_never_run_or_changed(self):
        record = paper('<script>alert(1)</script> Stimulation in 20 patients.',
                       'We studied 20 patients. We found that scores fell by 20% (p = 0.01) <img src=x onerror=alert(1)>. These results suggest benefit.')
        out = facts.card_facts(record)
        for fact in out['facts']:
            self.assertNotIn('<', fact)
        if out['q']:
            self.assertIn(out['q']['s'], whole_abstract(record))
            self.assertNotIn('<img', out['q']['s'])


if __name__ == '__main__':
    unittest.main()

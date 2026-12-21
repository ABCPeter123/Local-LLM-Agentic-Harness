import unittest

from jarvis_app_check import (average_share_repair, cent_scale_repair,
                              constant_assignment_repair, floor_share_repair, negative_input_repair,
                              normalize_generated_checks, percentage_tip_repair, single_share_repair)

HTML='''<html><body><script>
const totalCents = Math.round(bill * 100);
const shareCents = totalCents / people;
const remainder = totalCents % people;
shares.push(remainder > 0 ? shareCents + 1 : shareCents);
remainder--;
const maxShare = Math.max(...shares);
output.textContent = maxShare.toFixed(2);
</script></body></html>'''


class AppRepairTests(unittest.TestCase):
    def test_reassigned_constant_requires_browser_evidence(self):
        self.assertIsNone(constant_assignment_repair(HTML,[]))
        result=constant_assignment_repair(HTML,[{'error':'Assignment to constant variable.'}])
        self.assertIn('let remainder =',result)
        self.assertIsNone(constant_assignment_repair(result,[{'error':'Assignment to constant variable.'}]))

    def test_cent_scale_requires_measured_factor(self):
        self.assertIsNone(cent_scale_repair(HTML.replace('bill * 100','bill * 10'),[{'numeric_scale':100}]))
        source=HTML
        self.assertIn('(maxShare / 100).toFixed(2)',cent_scale_repair(source,[{'numeric_scale':100}]))
        self.assertIsNone(cent_scale_repair(source,[{'numeric_scale':0.01}]))

    def test_average_share_preserves_explicit_allocations(self):
        failure=[{'error':'Expected "36.67", found "36.68"'}]
        result=average_share_repair(HTML,failure,'Show the per-person amount.')
        self.assertIn('shares.push(shareCents)',result)
        self.assertIsNone(average_share_repair(HTML,failure,'Distribute the remainder per person.'))
        self.assertIsNone(average_share_repair(HTML,[{'error':'Expected "36.67", found "36.69"'}],
                                                'Show the per-person amount.'))

    def test_output_checkbox_is_moved_to_negative_input(self):
        plan=[['Invalid',[['fill','#bill','-5'],['click','#split'],['check','#share',False]]]]
        normalize_generated_checks(plan,'Validate negative bills and show output #share.')
        self.assertEqual(plan[0][1][-1],['valid','#bill',False])
        other=[['Checkbox',[['fill','#bill','-5'],['click','#split'],['check','#share',False]]]]
        normalize_generated_checks(other,'Check the #share checkbox.')
        self.assertEqual(other[0][1][-1],['check','#share',False])

    def test_percentage_and_single_share_use_requested_units(self):
        source='''<html><body><script>
function parseCents(value) { return Math.round(value * 100); }
const billCents = parseCents(billInput.value);
const tipCents = parseCents(tipInput.value);
const totalCents = billCents + tipCents;
const baseShare = totalCents / people;
const formatted = shares.map(s => s.toFixed(2)).join(', ');
</script></body></html>'''
        task='Show the per-person amount with tip (percentage).'
        failures=[{'error':'Expected "25.00", found "2500.00, 2500.00"'}]
        self.assertIsNone(percentage_tip_repair(source,[],task))
        fixed=percentage_tip_repair(source,failures,task)
        self.assertIn('billCents + Math.round(billCents * tipCents / 10000)',fixed)
        fixed=single_share_repair(fixed,failures,task)
        self.assertIn('(baseShare / 100).toFixed(2)',fixed)
        self.assertIsNone(single_share_repair(source,failures,'Allocate each share.'))

    def test_negative_constraint_requires_requested_input_and_browser_failure(self):
        html='<input type="number" id="bill"><input type="number" id="tip">'
        failures=[{'error':'["valid","#bill",false]: Expected validity false, found true'}]
        fixed=negative_input_repair(html,failures,'Validate negative bill or tip.')
        self.assertIn('id="bill" min="0"',fixed)
        self.assertIn('id="tip">',fixed)
        self.assertIsNone(negative_input_repair(html,failures,'Validate positive people.'))

    def test_calculates_expected_browser_values_from_inputs(self):
        task='Show the per-person amount. Use #bill, #people, #tip (percentage) and output #share.'
        plan=[['Tip',[['fill','#bill','50'],['fill','#people','4'],['fill','#tip','15'],
                      ['click','#split'],['text','#share','13.75']]]]
        normalize_generated_checks(plan,task)
        self.assertEqual(plan[0][1][-1][2],'14.38')
        source='<html><script>const shareCents = Math.floor(totalCents / people);</script></html>'
        result=floor_share_repair(source,[{'error':'Expected "14.38", found "14.37"'}],task)
        self.assertIn('Math.round(totalCents / people)',result)
        self.assertIsNone(floor_share_repair(source,[{'error':'Expected "14.38", found "14.20"'}],task))


if __name__=='__main__':unittest.main()

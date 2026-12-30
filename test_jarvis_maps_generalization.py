import unittest
from jarvis_freefall_browser import maps_navigation_request, google_maps_request, _maps_dir_url
NAV=["go to google maps and direct me to work from my current location","open google maps and get me directions to the airport","navigate to 10 downing street london on google maps","take me to the nearest pharmacy using google maps","google maps route from union station to cn tower","use google maps to find the way home","show me directions to costco on google maps","go on my google maps and guide me to my office","open maps google maps and navigate to my gym from here","Google Maps: how do I get to Pearson airport","can you open google maps and drive me to mom's house","google maps directions from toronto to montreal"]
NOT=["open google maps","go to google maps","what is google maps","search youtube for cats","open chrome and go to google.com","tell me about the history of google maps"]
class T(unittest.TestCase):
    def test_nav(self):
        miss=[p for p in NAV if not maps_navigation_request(p)]
        self.assertEqual(miss,[],miss)
    def test_not_nav(self):
        bad=[p for p in NOT if maps_navigation_request(p)]
        self.assertEqual(bad,[],bad)
    def test_personal_not_direct_url(self):
        for p in NAV[:1]+NAV[7:8]:
            r=google_maps_request(p)
            self.assertTrue(r is None or 'destination=work' not in r['url'].lower(),(p,r))
if __name__=='__main__':unittest.main()

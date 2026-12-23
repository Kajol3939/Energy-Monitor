import json
import unittest
from pathlib import Path
from event_grouping import group_archive, load_rules, signature, quantity_match, conflict

def rows(titles):
    return [[day,title,f'https://publisher{i}.example/news/{i}',source,'','Others'] for i,(day,title,source) in enumerate(titles)]
def groups_for(data):
    result=group_archive(data,{'storyUpdates':[]},{})
    return {u:frozenset(g) for g in result for u in g}
def sources_in(data,groups):
    return {frozenset(r[3] for r in data if r[2] in g) for g in set(groups.values())}

class EventGroupingTests(unittest.TestCase):
    def test_buyer_and_seller_with_capacity_detail(self):
        data=rows([
            ('2026-12-22','Shell completes sale of Sprng Energy group','Shell'),
            ('2026-12-22','Shell completes Sprng Energy sale','reNEWS'),
            ('2026-12-22','Aditya Birla completes Rs 17,200 crore Sprng Energy acquisition, builds 9.3 GW renewable platform','ET'),
            ('2026-12-22','Shell signs agreement to sell shareholding in solar developer Silicon Ranch Corporation','Shell'),
            ('2026-12-23','Shell Steps Further Back From Renewables With Silicon Ranch Sale','Energy Intelligence'),
        ])
        g=groups_for(data);self.assertEqual(g[data[0][2]],frozenset(r[2] for r in data[:3]));self.assertEqual(g[data[3][2]],frozenset(r[2] for r in data[3:]))
    def test_auction_and_units_and_location(self):
        data=rows([
            ('2026-12-22','RWE wins 240MW in Italian auction','reNEWS'),
            ('2026-12-22','RWE successful with around 240 megawatts of onshore wind and solar capacity in latest Italian renewables auction','RWE'),
            ('2026-12-22','RWE wins 340 MW in Italian auction','Other'),
            ('2026-12-18','Iberdrola strikes 403MW Greek wind deal','reNEWS'),
            ('2026-12-18','Iberdrola doubles its capacity in Greece to 847 MW with the acquisition of 403 MW of onshore wind','Iberdrola'),
        ])
        g=groups_for(data);self.assertEqual(g[data[0][2]],frozenset([data[0][2],data[1][2]]));self.assertNotIn(data[2][2],g);self.assertEqual(g[data[3][2]],frozenset([data[3][2],data[4][2]]))
        a,b=rows([('2026-12-22','RWE secures 1.8 GW wind farm','A'),('2026-12-22','RWE secures 1800 MW wind farm','B')]);self.assertTrue(quantity_match(signature(a),signature(b),'mw'))
    def test_seven_day_window(self):
        data=rows([
            ('2026-12-17','SSE secures Berwick Bank grid connection land','reNEWS'),
            ('2026-12-22','SSE Secures Land for 1.8 GW Berwick Bank Grid Connection in Northumberland','Offshore WIND'),
            ('2026-12-30','SSE secures Berwick Bank grid connection land','Other'),
        ])
        g=groups_for(data);self.assertEqual(g[data[0][2]],frozenset([data[0][2],data[1][2]]));self.assertNotIn(data[2][2],g)
    def test_papua_exact_variant_joins_reviewed_group(self):
        data=rows([
            ('2026-12-17','ExxonMobil reaches final investment decision on Papua LNG','ExxonMobil'),
            ('2026-12-17','Santos announces final investment decision on Papua LNG','Santos'),
            ('2026-12-17','Exxon and Partners Greenlight $14 Billion Papua LNG Plant','Bloomberg'),
            ('2026-12-17','ExxonMobil Reaches Final Investment Decision on Papua LNG','ExxonMobil'),
        ])
        g=group_archive(data,{}, {'baseline':[[r[2] for r in data[:3]]]})
        self.assertEqual(len(g),1);self.assertEqual(set(g[0]),{r[2] for r in data})
    def test_fund_grants_to_different_recipients(self):
        data=rows([
            ('2026-12-10','Paragon Energy Solutions Awarded First Round of Texas Advanced Nuclear Development Fund Grant','Paragon Energy Solutions'),
            ('2026-12-10','Texas Advanced Nuclear Energy Office Awards Terrestrial Energy Up to $7.9 Million Through Texas Advanced Nuclear Development Fund','Terrestrial Energy'),
            ('2026-12-10','Last Energy Awarded up to $7.87 Million Through Texas Advanced Nuclear Development Fund','Last Energy'),
        ])
        self.assertEqual(group_archive(data,{},{}),[])
    def test_different_bus_orders_and_mou_counterparties(self):
        data=rows([
            ('2026-12-10','SWITCH Mobility secures order for 593 electric buses under PM-eBus Sewa scheme','ET'),
            ('2026-12-06','Centre sanctions 50 electric buses for Himachal Pradesh under PM-eBus Sewa','ETEnergyworld'),
            ('2026-12-12','EESL signs MoU with Telangana govt on BESS projects','TOI'),
            ('2026-12-10','NTPC Green Energy signs MoU with Telangana to develop up to 9 GW renewable projects','ETEnergyworld'),
        ])
        self.assertEqual(group_archive(data,{},{}),[])
    def test_restart_counts_milestones_and_explicit_update(self):
        data=rows([
            ('2026-12-07','LG Energy Solution resumes production at ten global plants after cyberattack','Reuters'),
            ('2026-12-08','LG Energy Solution resumes production at 13 of its 15 plants after cyberattack','Reuters'),
            ('2026-12-08','LG Energy Solution resumes production at 13 factories after cyberattack','Aju'),
        ])
        self.assertTrue(conflict(signature(data[0]),signature(data[1])))
        g=group_archive(data,{}, {'baseline':[[r[2] for r in data]],'separate':[[data[0][2],data[1][2]],[data[0][2],data[2][2]]]})
        self.assertEqual(g,[[data[1][2],data[2][2]]])
        self.assertEqual(group_archive(data[:2],{'storyUpdates':[[data[1][2],data[0][2],'Later restart']]},{'baseline':[[data[0][2],data[1][2]]]}),[])
    def test_different_project_milestones(self):
        data=rows([
            ('2026-12-12','Shell reaches final investment decision on North Sea Wind Alpha project','A'),
            ('2026-12-14','Shell begins construction on North Sea Wind Alpha project','B'),
            ('2026-12-15','Shell starts commercial operations on North Sea Wind Alpha project','C'),
        ])
        self.assertEqual(group_archive(data,{},{}),[])
    def test_full_seed_disjoint_deterministic(self):
        import collector
        s=collector.load_snapshot(Path('/nonexistent/snapshot.json'))
        g=group_archive(s['articles'],s['edition'],load_rules())
        self.assertEqual(g,group_archive(s['articles'],s['edition'],load_rules()))
        urls=[u for group in g for u in group]
        self.assertEqual(len(urls),len(set(urls)))
        self.assertGreater(len(g),350)
        self.assertTrue(set(urls)<={r[2] for r in s['articles']})

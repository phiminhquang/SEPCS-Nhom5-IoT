import pathlib
import sys
import unittest
from unittest.mock import patch
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[2]/'cloud_hub'))
from sepcs_cloud_hub import SepcsFusionHub

class MeasuredSessionsTests(unittest.TestCase):
    def close_session(self,start_extra=None,end_extra=None):
        hub=SepcsFusionHub()
        start={'state':'NORMAL','priorityLevel':'P5','slots':[{'id':'A01','status':'CHARGING','chargePower':100,**(start_extra or {})}]}
        end={'state':'NORMAL','priorityLevel':'P5','slots':[{'id':'A01','status':'EMPTY','chargePower':0,**(end_extra or {})}]}
        records=[]
        with patch.object(hub,'enqueue_supabase_insert',side_effect=lambda table,rows:records.extend(rows) if table=='charging_sessions' else None):
            hub._handle_esp_status(start)
            hub._handle_esp_status(end)
        self.assertEqual(len(records),1)
        return records[0]

    def test_missing_measurements_are_not_invented(self):
        record=self.close_session()
        self.assertIsNone(record['start_soc'])
        self.assertIsNone(record['end_soc'])
        self.assertIsNone(record['target_soc'])
        self.assertIsNone(record['energy_kwh'])
        self.assertEqual(record['measurement_source'],'telemetry')

    def test_energy_uses_actual_counter_difference(self):
        record=self.close_session({'soc':30,'energy_kwh_total':12.5},{'soc':45,'targetSoc':80,'energy_kwh_total':13.25})
        self.assertEqual(record['energy_kwh'],0.75)
        self.assertEqual(record['start_soc'],30)
        self.assertEqual(record['end_soc'],45)

    def test_decreasing_meter_counter_is_not_a_valid_measurement(self):
        record=self.close_session({'energy_kwh_total':12.5},{'energy_kwh_total':1})
        self.assertIsNone(record['energy_kwh'])

    def test_infinite_meter_values_are_rejected(self):
        record=self.close_session({'energy_kwh_total':12.5},{'energy_kwh_total':'Infinity'})
        self.assertIsNone(record['energy_kwh'])

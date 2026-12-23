"""Guard the sustained thermal profile so a runaway workload cannot cook the phone."""
import re
from pathlib import Path
import unittest

REPO = Path(__file__).resolve().parents[3]
SOURCE = REPO / 'src/cpufreq/s9p-cpufreq.c'


class ThermalPolicy(unittest.TestCase):
    def test_sustained_thermal_levels_stay_below_70c(self):
        text = SOURCE.read_text()
        for table, ceiling in (('s9p_thermal_big', 70),
                               ('s9p_thermal_little', 70),
                               ('s9p_thermal_gpu', 70)):
            match = re.search(
                rf'static const struct s9p_thermal_level {table}\[\] = \{{(.*?)\n\}};',
                text, re.S)
            self.assertIsNotNone(match, table)
            levels = [(int(freq), int(temp)) for freq, temp in re.findall(
                r'\{\s*(\d+),\s*(\d+)\s*\}', match.group(1))]
            self.assertGreater(len(levels), 1, table)
            self.assertEqual(levels[0][1], 0, table)
            temperatures = [temp for _, temp in levels]
            self.assertEqual(temperatures, sorted(temperatures), table)
            self.assertLessEqual(max(temperatures), ceiling, table)


if __name__ == '__main__':
    unittest.main()

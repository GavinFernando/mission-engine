# Ground truth

Copy `ground_truth_competitors_EXAMPLE.csv`, replace the dummy rows with 5-8 REAL competitors and fill the
cells from their own websites / annual reports (put the page you used in `source_url`).
Columns = field names of the mission. Empty cell = not scored. Lists use `;`.

    mission run missions/competitor_intelligence.json
    mission eval 1 eval/ground_truth_competitors.csv --manual-minutes 40 --out eval/report_run1.json

Rules for an honest evaluation: write the ground truth BEFORE looking at the engine's output, use one
source per value, and keep the same file for every run so numbers stay comparable.

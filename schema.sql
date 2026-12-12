PRAGMA foreign_keys = ON;

CREATE TABLE instrument (
    tag TEXT PRIMARY KEY CHECK(length(trim(tag)) > 0),
    unit TEXT NOT NULL,
    lrv REAL NOT NULL,
    urv REAL NOT NULL CHECK(urv > lrv),
    tolerance_pct REAL NOT NULL CHECK(tolerance_pct > 0 AND tolerance_pct <= 100),
    interval_days INTEGER NOT NULL CHECK(interval_days BETWEEN 1 AND 3650)
) STRICT;

CREATE TABLE calibration (
    run_id TEXT PRIMARY KEY CHECK(length(trim(run_id)) > 0),
    tag TEXT NOT NULL REFERENCES instrument(tag),
    checked_on TEXT NOT NULL CHECK(length(checked_on)=10 AND date(checked_on,'+0 days') IS checked_on),
    reference_id TEXT NOT NULL CHECK(length(trim(reference_id)) > 0),
    uncertainty_pct REAL NOT NULL CHECK(uncertainty_pct BETWEEN 0 AND 100),
    UNIQUE(tag, checked_on)
) STRICT;

-- Stage the samples first. The parent must exist by commit time.
CREATE TABLE reading (
    run_id TEXT NOT NULL REFERENCES calibration(run_id) DEFERRABLE INITIALLY DEFERRED,
    direction TEXT NOT NULL CHECK(direction IN ('up','down')),
    point_pct INTEGER NOT NULL CHECK(point_pct IN (0,25,50,75,100)),
    measured_ma REAL NOT NULL CHECK(measured_ma BETWEEN 0 AND 30),
    PRIMARY KEY(run_id, direction, point_pct)
) STRICT, WITHOUT ROWID;

CREATE TRIGGER seal_complete_run BEFORE INSERT ON calibration
BEGIN
    SELECT RAISE(ABORT, 'duplicate calibration')
    WHERE EXISTS (SELECT 1 FROM calibration WHERE run_id=NEW.run_id
                  OR (tag=NEW.tag AND checked_on=NEW.checked_on));
    SELECT RAISE(ABORT, 'expected two complete five-point sweeps')
    WHERE (SELECT count(*) FROM reading WHERE run_id=NEW.run_id) <> 10;
END;

CREATE TRIGGER closed_run BEFORE INSERT ON reading
WHEN EXISTS (SELECT 1 FROM calibration WHERE run_id=NEW.run_id)
BEGIN SELECT RAISE(ABORT, 'sealed readings'); END;

CREATE TRIGGER unique_tag BEFORE INSERT ON instrument
WHEN EXISTS (SELECT 1 FROM instrument WHERE tag=NEW.tag)
BEGIN SELECT RAISE(ABORT, 'register a new tag revision'); END;

CREATE TRIGGER freeze_spec BEFORE UPDATE ON instrument
BEGIN SELECT RAISE(ABORT, 'immutable specification'); END;
CREATE TRIGGER keep_spec BEFORE DELETE ON instrument
BEGIN SELECT RAISE(ABORT, 'immutable specification'); END;
CREATE TRIGGER freeze_run BEFORE UPDATE ON calibration
BEGIN SELECT RAISE(ABORT, 'sealed run'); END;
CREATE TRIGGER keep_run BEFORE DELETE ON calibration
BEGIN SELECT RAISE(ABORT, 'sealed run'); END;
CREATE TRIGGER freeze_point BEFORE UPDATE ON reading
BEGIN SELECT RAISE(ABORT, 'immutable reading'); END;
CREATE TRIGGER keep_point BEFORE DELETE ON reading
BEGIN SELECT RAISE(ABORT, 'immutable reading'); END;

CREATE VIEW point_error AS
SELECT r.run_id, c.tag, r.direction, r.point_pct,
       i.lrv + (i.urv-i.lrv) * r.point_pct / 100.0 AS input_value, i.unit,
       4 + 0.16*r.point_pct AS expected_ma, r.measured_ma,
       round((r.measured_ma - (4 + 0.16*r.point_pct)) * 100 / 16, 8) AS error_pct
FROM reading r JOIN calibration c USING(run_id) JOIN instrument i USING(tag);

CREATE VIEW run_result AS
WITH paired AS (
    SELECT run_id, point_pct, max(abs(error_pct)) AS worst,
           max(error_pct)-min(error_pct) AS hysteresis,
           avg(error_pct) AS bias
    FROM point_error GROUP BY run_id, point_pct
), totals AS (
    SELECT run_id, max(worst) AS peak_pct, round(max(hysteresis),8) AS hysteresis_pct,
           round(avg(bias),8) AS bias_pct
    FROM paired GROUP BY run_id
)
SELECT c.*, t.peak_pct, t.hysteresis_pct, t.bias_pct, i.tolerance_pct,
       CASE WHEN round(t.peak_pct+c.uncertainty_pct,8) <= i.tolerance_pct THEN 'PASS'
            WHEN round(t.peak_pct-c.uncertainty_pct,8) > i.tolerance_pct THEN 'FAIL'
            ELSE 'REVIEW' END AS verdict,
       date(c.checked_on, '+' || i.interval_days || ' days') AS due_on
FROM calibration c JOIN totals t USING(run_id) JOIN instrument i USING(tag);

CREATE VIEW trend AS
SELECT *, round(bias_pct - lag(bias_pct) OVER history, 8) AS bias_change_pct,
       row_number() OVER (PARTITION BY tag ORDER BY checked_on DESC) AS recency
FROM run_result WINDOW history AS (PARTITION BY tag ORDER BY checked_on);

CREATE VIEW latest AS
SELECT i.tag, t.run_id, t.checked_on, t.verdict, t.peak_pct, t.hysteresis_pct,
       t.bias_change_pct, t.due_on
FROM instrument i LEFT JOIN trend t ON i.tag=t.tag AND t.recency=1;

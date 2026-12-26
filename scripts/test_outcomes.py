"""Exercise scripted outcomes without running Sea Power.

Feed the authored conditions a sequence of observations. This models a single
successful or failed attempt, not the AI, pathfinding, scoring or save system.
Named formations are represented by the leader and one surviving wingman.
"""
import ast
from itertools import product
import math
import re
import unittest

from sentinel import CAMPAIGN, load_missions, position, read_ini, route, timeline


campaign = read_ini(CAMPAIGN / "campaign.ini")
nodes = timeline(campaign)
missions = load_missions(nodes)
FLAG = "Taskforce1Vessel1"
SUB = "Taskforce1Submarine1"
HOSTILE_SUB = "Taskforce2Submarine1"
LEAD, SECOND, THIRD = (f"Taskforce2Vessel{i}" for i in range(1, 4))
BLUE, RED = "Taskforce1", "Taskforce2"


def logic(expression, conditions):
    """Only accept the condition names, parentheses and three boolean operators."""
    source = re.sub(r"<(\w+)>", lambda m: str(conditions[m[1]]), expression)
    source = re.sub(r"\b(AND|OR|NOT)\b", lambda m: m[0].lower(), source)

    def truth(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, bool):
            return node.value
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            return not truth(node.operand)
        if isinstance(node, ast.BoolOp):
            return (all if isinstance(node.op, ast.And) else any)(map(truth, node.values))
        raise ValueError(expression)

    return truth(ast.parse(source, mode="eval").body)


class Attempt:
    def __init__(self, code, flags=(), *, deployed=(FLAG,)):
        self.mission = missions[code]
        self.flags = set(flags)
        self.deployed = set(deployed)
        self.sunk = set()
        self.recovered = set()
        self.under_attack = set()
        self.fired = set()
        self.entered = set()
        self.messages = []
        self.completed = set()
        self.failed = set()
        self.canceled = set()
        self.winner = None
        self.time = 0
        self.reports = []
        self.delivered = 0
        self.timers = set()
        self.groups = {v["DynamicGenerationGroupIdentifier"]: (name, name + "_wing")
                       for name, v in self.mission.items() if "DynamicGenerationGroupIdentifier" in v}
        self.combat = {unit for group in self.groups.values() for unit in group}
        self.triggers = {k: v for k, v in self.mission.items() if re.fullmatch(r"Trigger\d+", k)}
        self.start = {k: 0 for k, v in self.triggers.items() if not v.getboolean("Disabled", False)}

    def condition(self, section, key, trigger, positions, troops):
        prefix = f"Condition_{key}_"
        kind = section[prefix + "Type"]
        if kind == "Time":
            return self.time - self.start[trigger] >= int(section[prefix + "Time"])
        if kind == "TriggerCompleted":
            return set(section[prefix + "Triggers"].split(",")) <= self.fired
        if kind == "VariableCheck":
            return section[prefix + "Variable"] in self.flags
        if kind == "HasNoUnitsOfType":
            stem = section[prefix + "Taskforce"] + section[prefix + "UnitType"]
            assigned = {name for name in self.mission if re.fullmatch(stem + r"\d+", name)}
            if not assigned:
                raise ValueError(f"No matching authored units for {stem}")
            return assigned <= self.sunk | self.recovered
        if kind == "NoIncomingWeapons":
            return section[prefix + "Taskforce"] not in self.under_attack
        units = set(section.get(prefix + "Units", "").split(",")) - {""}
        if prefix + "UnitsSpawnAnchor" in section:
            # The deployed group excludes the fixed ship already on station.
            units = self.deployed
        if prefix + "DynamicGenerationGroupIdentifiers" in section:
            for group in section[prefix + "DynamicGenerationGroupIdentifiers"].split(","):
                units.update(self.groups[group])
        if kind == "UnitDestroyed":
            return len(self.sunk & units) >= int(section.get(prefix + "MinimumUnits", len(units)))
        if kind == "UnitsInTheArea":
            # Sea Power remembers a satisfied area condition while the trigger
            # waits for its other conditions, even if the unit sails back out.
            if (trigger, key) in self.entered:
                return True
            if not units:
                units = {section[prefix + "Taskforce"] + section[prefix + "UnitType"]}
            center = position(section[prefix + "PositionNM"])
            radius = float(section[prefix + "AreaRadiusNM"])
            present = {u for u in units - self.sunk if u in positions
                       and math.dist(center, positions[u]) <= radius}
            if (len(present) >= int(section.get(prefix + "MinimumUnits", 1))
                    and sum(troops.get(u, 0) for u in present) >= int(section.get(prefix + "MinimumTroops", 0))):
                self.entered.add((trigger, key))
                return True
            return False
        raise ValueError(kind)

    def tick(self, at, *, sunk=(), recovered=(), under_attack=(), positions=None, troops=None):
        """Supply absolute elapsed seconds and current positions for active triggers."""
        if at < self.time or self.winner:
            raise ValueError("Attempt already over or clock went backwards")
        self.time = at
        self.sunk.update(sunk)
        self.recovered.update(recovered)
        self.under_attack = set(under_attack)
        for key, t in self.triggers.items():
            if key in self.fired or key not in self.start:
                continue
            names = re.findall(r"<(\w+)>", t["ConditionsCompleted"])
            states = {n: self.condition(t, n, key, positions or {}, troops or {}) for n in names}
            if not logic(t["ConditionsCompleted"], states):
                continue
            self.fired.add(key)
            # A later action can overwrite an objective already shown as complete.
            statuses = {"Completed": self.completed, "Failed": self.failed, "Cancel": self.canceled}
            for suffix, destination in statuses.items():
                action = "Action_Objectives" + suffix
                if action in t:
                    goals = t[action].split(",")
                    for current in statuses.values():
                        current.difference_update(goals)
                    destination.update(goals)
            if "Action_Taskforce1_Message" in t:
                self.messages.append(t["Action_Taskforce1_Message"])
            for other in t.get("Action_DisableTriggers", "").split(","):
                self.start.pop(other, None)
            for action in ("Action_EnableTriggers", "Action_ReactivateTriggers"):
                if action in t:
                    for other in t[action].split(","):
                        self.start[other] = at
            if "Action_VariableSet" in t:
                flag, state = t["Action_VariableSet"].split(",")
                (self.flags.add if state == "True" else self.flags.discard)(flag)
            if "Action_MissionTimer" in t:
                (self.timers.add if t["Action_MissionTimer"] == "Show" else self.timers.discard)(
                    t["Action_MissionTimerId"])
            if "Action_UnitRevealToTaskforce" in t:
                self.reports.append((t["Action_UnitRevealToTaskforce"], t["Action_Units"],
                                     int(t["Action_UnitRevealTime"])))
            self.delivered += int(t.get("Action_DeliverTroops", 0))
            if t.getboolean("Action_EndMission", False):
                self.winner = t["Action_Victory"]
                # The debrief leaves untouched objectives "In Progress".
                pending = set(self.mission["Taskforce1_Objectives"]) - self.completed - self.failed - self.canceled
                if pending:
                    raise AssertionError(f"{key} ended with open objectives: {pending}")
                break
        return self.winner


class Outcomes(unittest.TestCase):
    def test_primary_goals_resolve_only_on_success(self):
        for code, mission in missions.items():
            primary = {k for k, v in mission["Taskforce1_Objectives"].items() if v.endswith(",Main")}
            self.assertTrue(primary, code)
            for goal in primary:
                self.assertEqual(mission["Taskforce1_Objectives"][goal].split(",")[2], "Fail", code)
            wins = [v for v in mission.values() if v.get("Action_Victory") == BLUE]
            self.assertEqual(len(wins), 1, code)
            self.assertTrue(primary <= set(wins[0]["Action_ObjectivesCompleted"].split(",")), code)
            self.assertIsNone(Attempt(code).tick(5), code)

    def test_must_finish_the_entire_surface_group(self):
        for code, targets in [("01", [SECOND, THIRD]), ("03", []), ("06", []), ("06A", [SECOND])]:
            run = Attempt(code)
            required = run.combat.union(targets)
            self.assertTrue(run.combat)
            for last in required:
                with self.subTest(code=code, survivor=last):
                    run = Attempt(code)
                    self.assertIsNone(run.tick(300, sunk=required - {last}))
                    self.assertEqual(run.tick(305, sunk=[last]), BLUE)
                    self.assertEqual(run.completed, set(run.mission["Taskforce1_Objectives"]))
                    self.assertEqual(Attempt(code).tick(305, sunk=required | {FLAG}), RED)

    def test_convoy_thresholds_and_finish_order(self):
        for code, total, needed in [("02", 2, 2), ("04A", 4, 3), ("05A", 3, 2), ("05", 3, 2)]:
            ships = [f"Taskforce3Vessel{i+1}" for i in range(total)]
            exits = {s: route(missions[code][s])[-2] for s in ships[:needed]}
            for battle_first in (True, False):
                with self.subTest(code=code, battle_first=battle_first):
                    run = Attempt(code)
                    self.assertIsNone(run.tick(10, sunk=ships[needed:],
                                               positions=dict(list(exits.items())[:-1])))
                    if battle_first:
                        self.assertIsNone(run.tick(15, sunk=run.combat))
                    result = run.tick(20, positions=exits)
                    if code != "04A" and not battle_first:
                        self.assertIsNone(result)
                        self.assertIsNone(run.tick(21, sunk=[LEAD]))
                        result = run.tick(30, sunk=run.combat)
                    self.assertEqual(result, BLUE)
                    if code == "05":
                        self.assertIn("SS_DarwinLoss", run.flags)
            self.assertEqual(Attempt(code).tick(20, sunk=ships[needed-1:]), RED)
            run = Attempt(code)
            self.assertEqual(run.tick(20, sunk=run.combat | {FLAG}, positions=exits), RED)
            if code in {"05", "05A"}:
                run = Attempt(code)
                self.assertIsNone(run.tick(10, sunk={"Taskforce1Vessel2"}))
                self.assertEqual(run.tick(20, sunk=run.combat, positions=exits), BLUE)
            if code != "04A":
                delivery = "EscortConvoy" if code == "02" else "DefendConvoy"
                run = Attempt(code)
                self.assertIsNone(run.tick(20, positions=exits))
                self.assertEqual(run.tick(30, sunk=run.combat.union(ships[needed-1:])), RED)
                self.assertIn(delivery, run.failed)
                self.assertNotIn(delivery, run.completed)
                run = Attempt(code)
                self.assertIsNone(run.tick(20, positions=exits))
                self.assertEqual(run.tick(30, sunk={FLAG}), RED)
                self.assertEqual(run.completed, {delivery})

    def test_submarines_must_return_after_the_kill(self):
        for code, target, reward in [("03A", SECOND, "SS_SabangDenied"), ("06B", LEAD, "SS_LedgerDenied")]:
            with self.subTest(code=code):
                run = Attempt(code)
                exit_at = position(run.mission["Trigger3"]["Condition_Condition1_PositionNM"])
                self.assertIsNone(run.tick(50, positions={SUB: exit_at}))
                self.assertIsNone(run.tick(100, sunk=[target]))
                self.assertIsNone(run.tick(101))
                self.assertNotIn(reward, run.flags)
                self.assertEqual(run.tick(400, positions={SUB: exit_at}), BLUE)
                self.assertIn(reward, run.flags)
                run = Attempt(code)
                self.assertIsNone(run.tick(100, sunk=[target]))
                self.assertEqual(run.tick(400, sunk=[SUB], positions={SUB: exit_at}), RED)
                self.assertEqual(run.completed, {"DestroySupportShip"})
                self.assertEqual(run.failed, {"SubMustSurvive", "BreakContact"})
                self.assertNotIn(reward, run.flags)
                run = Attempt(code)
                self.assertEqual(run.tick(50, sunk=[SUB]), RED)
                self.assertFalse(run.completed)
                self.assertEqual(run.canceled, {"DestroySupportShip", "BreakContact"})
                self.assertNotIn(reward, run.flags)

    def test_partial_victories_survive_later_defeat(self):
        for code, objective, targets in [
                ("01", "DestroyRaiderGroup", None), ("01", "DestroySupportShip", {SECOND, THIRD}),
                ("02", "DestroyInterceptors", None), ("04", "DestroyBreakoutGroup", None),
                ("04", "DestroyEnemySub", {HOSTILE_SUB}), ("05A", "DestroyRaiders", None),
                ("05", "DestroyMainThrust", None)]:
            losses = [{FLAG}]
            if code in {"02", "05A", "05"}:
                losses.append({"Taskforce3Vessel1", "Taskforce3Vessel2"})
            for loss in losses:
                with self.subTest(code=code, earned=objective, loss=loss):
                    run = Attempt(code)
                    self.assertIsNone(run.tick(300, sunk=targets or run.combat))
                    self.assertIn(objective, run.completed)
                    self.assertEqual(run.tick(400, sunk=loss), RED)
                    self.assertIn(objective, run.completed)
                    self.assertTrue(run.failed)
                    self.assertFalse(run.timers)

    def test_darwin_requires_a_surviving_deployed_ship(self):
        exits = {s: route(missions["05"][s])[-2] for s in ("Taskforce3Vessel1", "Taskforce3Vessel2")}
        for size in (1, 2, 4, 12):
            deployed = [f"ship{i}" for i in range(size)]
            for last_lost in (False, True):
                with self.subTest(size=size, last_lost=last_lost):
                    run = Attempt("05", deployed=deployed)
                    self.assertIsNone(run.tick(10, sunk=deployed[:-1]))
                    last = {deployed[-1]} if last_lost else set()
                    result = run.tick(60, sunk=run.combat | last, positions=exits)
                    self.assertEqual(result, RED if last_lost else BLUE)
                    self.assertEqual("GroupSurvives" in run.completed, not last_lost)

    def test_two_transfer_routes_and_deadline(self):
        helo = "Taskforce1Helicopter"
        for carrier, area in [(helo, (0, -1.5)), (FLAG, (0, 2.5))]:
            with self.subTest(carrier=carrier):
                run = Attempt("03B")
                run.tick(1, positions={FLAG: (-15, 4)})
                self.assertEqual(run.timers, {"IslandTransfer"})
                self.assertIsNone(run.tick(60, positions={carrier: area}, troops={carrier: 7}))
                self.assertEqual(run.delivered, 0)
                self.assertIsNone(run.tick(2399, positions={carrier: area}, troops={carrier: 8}))
                self.assertEqual(run.delivered, 8)
                self.assertFalse(run.timers)
                self.assertNotIn("SS_RelayOnline", run.flags)
                self.assertIsNone(run.tick(2401))
                self.assertEqual(run.tick(4000, positions={FLAG: (-15, 4)}), BLUE)
                self.assertIn("SS_RelayOnline", run.flags)
                self.assertEqual(run.completed, {"Restore", "Survive", "Withdraw"})
                late = Attempt("03B")
                self.assertEqual(late.tick(2400, positions={carrier: area}, troops={carrier: 8}), RED)
                self.assertEqual(late.delivered, 0)
        both = Attempt("03B")
        both.tick(1200, positions={FLAG: (0, 2.5), helo: (0, -1.5)}, troops={FLAG: 8, helo: 8})
        self.assertEqual(both.delivered, 8)

    def test_boat_team_after_transport_loss(self):
        run = Attempt("03B")
        run.tick(1)
        run.flags.add("SS_TransportLost")
        run.tick(50)
        self.assertIn("TransportLost", run.messages)
        self.assertNotIn("Trigger3", run.start)  # Hide the unusable helicopter circle.
        self.assertEqual(run.timers, {"IslandTransfer"})
        run.tick(1800, positions={FLAG: (0, 2.5)}, troops={FLAG: 8})
        self.assertEqual(run.delivered, 8)
        self.assertEqual(run.messages[-1], "BoatOnline")
        self.assertFalse(run.timers)
        self.assertEqual(run.tick(1900, sunk={FLAG}), RED)
        self.assertEqual(run.completed, {"Restore"})
        self.assertEqual(run.failed, {"Survive", "Withdraw"})
        self.assertNotIn("SS_RelayOnline", run.flags)
        early = Attempt("03B")
        self.assertEqual(early.tick(60, sunk={FLAG}), RED)
        self.assertEqual(early.canceled, {"Restore", "Withdraw"})

    def test_picket_closes_the_optional_search(self):
        arrivals = {s: route(missions["04A"][s])[-2] for s in
                    ("Taskforce3Vessel1", "Taskforce3Vessel2", "Taskforce3Vessel3")}
        merchants = ["Taskforce3Vessel1", "Taskforce3Vessel4"]
        for loss in ([], [FLAG], merchants, [FLAG] + merchants):
            for kill_time in (None, 30, 1300, 1400):
                with self.subTest(loss=loss, kill_time=kill_time):
                    run = Attempt("04A")
                    for t in (30, 1200, 1300):
                        self.assertIsNone(run.tick(t, sunk=[HOSTILE_SUB] if t == kill_time else []))
                    self.assertEqual("Taskforce1DatumA01messageMessage" in run.messages, kill_time != 30)
                    casualties = loss + ([HOSTILE_SUB] if kill_time == 1400 else [])
                    result = run.tick(1400, sunk=casualties, positions=arrivals)
                    self.assertEqual(result, RED if loss else BLUE)
                    self.assertEqual("SS_PicketReport" in run.flags, not loss)
                    self.assertEqual("DestroyEnemySub" in run.completed, kill_time is not None)
                    self.assertEqual("DestroyEnemySub" in run.canceled, kill_time is None)

    def test_lombok_search_runs_from_end_of_surface_action(self):
        run = Attempt("04")
        self.assertIsNone(run.tick(1200))
        self.assertIn("Taskforce1DatumA01reportMessage", run.messages)
        self.assertFalse(run.timers)
        self.assertIsNone(run.tick(3600, sunk=run.combat))
        self.assertEqual(run.timers, {"LombokSearch"})
        self.assertIsNone(run.tick(4499))
        self.assertEqual(run.tick(4500), BLUE)
        self.assertFalse(run.timers)
        self.assertNotIn("SS_LombokSub", run.flags)
        self.assertNotIn("DestroyEnemySub", run.completed)
        self.assertIn("DestroyEnemySub", run.canceled)
        for sub_first in (True, False):
            run = Attempt("04")
            first, second = run.combat, {HOSTILE_SUB}
            if sub_first:
                first, second = second, first
            self.assertIsNone(run.tick(500, sunk=first))
            self.assertIsNone(run.tick(1200))
            self.assertNotIn("Taskforce1DatumA01reportMessage", run.messages)
            self.assertEqual(run.timers, set() if sub_first else {"LombokSearch"})
            self.assertEqual(run.tick(1300, sunk=second), BLUE)
            self.assertEqual(run.flags, {"SS_LombokSub", "SS_LombokClear"})
            self.assertIn("DestroyEnemySub", run.completed)
            self.assertFalse(run.timers)
        run = Attempt("04")
        run.tick(300, sunk=run.combat)
        self.assertEqual(run.tick(1200, sunk=[FLAG]), RED)

    def test_hammer_targets_and_survival(self):
        aircraft = [f"Taskforce1Aircraft{n}" for n in range(1, 4)]
        for first, last in [(LEAD, THIRD), (THIRD, LEAD)]:
            run = Attempt("05B")
            self.assertIsNone(run.tick(60, sunk=[first, SECOND] + aircraft[:2]))
            self.assertEqual(run.tick(70, sunk=[last]), BLUE)
            self.assertIn("SS_HammerStrike", run.flags)
        run = Attempt("05B")
        self.assertEqual(run.tick(60, sunk=[LEAD, THIRD] + aircraft), RED)
        self.assertNotIn("SS_HammerStrike", run.flags)

    def test_hammer_recovery_without_a_second_flight(self):
        aircraft = [f"Taskforce1Aircraft{n}" for n in range(1, 4)]
        for lost in range(3):
            with self.subTest(lost=lost):
                run = Attempt("05B")
                self.assertIsNone(run.tick(60, recovered=aircraft[lost:2], sunk=aircraft[:lost]))
                run.tick(600, recovered=aircraft[2:])
                if not run.winner:
                    run.tick(601)
                self.assertEqual(run.winner, RED)
                self.assertIn("StrikePackageMustSurvive", run.completed)
                self.assertNotIn("SS_HammerStrike", run.flags)

        # The last jet can recover with a salvo still in flight.
        run = Attempt("05B")
        self.assertIsNone(run.tick(60, recovered=aircraft[:1], sunk=[LEAD]))
        self.assertIsNone(run.tick(120, sunk=aircraft[1:], under_attack=[RED]))
        self.assertIsNone(run.tick(180, under_attack=[RED]))
        self.assertEqual(run.tick(200, sunk=[THIRD]), BLUE)
        self.assertIn("SS_HammerStrike", run.flags)


def meets(requirements, flags):
    for condition in requirements.split("|"):
        name, op = condition.split(",")
        if op not in ("IsTrue", "IsFalse"):
            raise ValueError(condition)
        if (name in flags) != (op == "IsTrue"):
            return False
    return True


class FollowThrough(unittest.TestCase):
    def test_retries_keep_support_but_discard_previous_attempts(self):
        # Sea Power saves campaign variables even when a mission fails.
        with self.subTest(code="03B"):
            run = Attempt("03B", {"SS_TransportLost", "SS_TeamAshore"})
            run.tick(1)
            run.tick(10)
            self.assertIn("Trigger3", run.start)
            self.assertNotIn("TransportLost", run.messages)
            self.assertEqual(run.tick(2400), RED)
        with self.subTest(code="04"):
            run = Attempt("04", {"SS_LombokSub", "SS_PicketReport"})
            run.tick(10)
            self.assertTrue(run.reports)
            run.tick(60, sunk=run.combat)
            self.assertEqual(run.tick(960), BLUE)
            self.assertNotIn("SS_LombokSub", run.flags)
        with self.subTest(code="05"):
            run = Attempt("05", {"SS_DarwinLoss", "SS_DarwinStores", "SS_HammerStrike"})
            run.tick(5)
            arrivals = {"Taskforce3Vessel1": (34, 2.3), "Taskforce3Vessel2": (33, 0.9)}
            self.assertEqual(run.tick(400, sunk=run.combat, positions=arrivals), BLUE)
            self.assertIn("SS_HammerStrike", run.flags)
            self.assertTrue(meets(campaign["RibbonAward_LifelineUK"]["AwardByVariableAND"], run.flags))

    def test_side_missions_can_be_taken_or_skipped_independently(self):
        rewards = {"03A": "SS_SabangDenied", "03B": "SS_RelayOnline", "04A": "SS_PicketReport",
                   "05A": "SS_DarwinStores", "05B": "SS_HammerStrike",
                   "06A": "SS_ShieldReport", "06B": "SS_LedgerDenied"}
        for choices in product((False, True), repeat=len(rewards)):
            won = {k for k, selected in zip(rewards, choices) if selected}
            done, flags, expired = set(), set(), set()
            for number, node in nodes.items():
                code = node.get("MapShortName_en")
                if node.get("Parents"):
                    self.assertIn(int(node["Parents"]), done)
                if code in rewards and code not in won:
                    continue
                self.assertNotIn(code, expired)
                done.add(number)
                for other in nodes.values():
                    if other.get("ExpiresAfterMissionComplete") == str(number):
                        expired.add(other["MapShortName_en"])
                if code is None:
                    continue
                if code in won:
                    outcome, = [v for v in missions[code].values() if v.get("Action_Victory") == BLUE]
                    self.assertEqual(outcome["Action_VariableSet"], rewards[code] + ",True")
                    flags.add(rewards[code])
                if code in ("03", "04", "06"):
                    origin, contacts = {"03": ("03B", LEAD + "," + SECOND), "04": ("04A", LEAD),
                                        "06": ("06A", LEAD)}[code]
                    run = Attempt(code, flags)
                    run.tick(10)
                    self.assertEqual(run.reports, [(BLUE + "|Identify", contacts, 180)] if origin in won else [])
                if code in ("03", "05", "06"):
                    origin, target = {"03": ("03A", THIRD), "05": ("05B", "Taskforce2Aircraft2"),
                                      "06": ("06B", "Taskforce2Aircraft2")}[code]
                    self.assertEqual(meets(missions[code][target]["SpawnByVariableAND"], flags), origin not in won)
                if code == "05":
                    self.assertEqual(meets(node["TaskForceModeRearmByVariableAND"], flags), "05A" in won)
            self.assertEqual(expired, set(rewards))
            self.assertIn(max(nodes), done)

    def test_merchants_must_survive_for_lifeline_award(self):
        for loss, supplied in product((False, True), repeat=2):
            run = Attempt("05", ["SS_DarwinStores"] if supplied else [])
            arrivals = {"Taskforce3Vessel1": (34, 2.3), "Taskforce3Vessel2": (33, 0.9)}
            casualties = {"Taskforce3Vessel3"} if loss else set()
            self.assertEqual(run.tick(400, sunk=run.combat | casualties, positions=arrivals), BLUE)
            self.assertEqual(meets(campaign["RibbonAward_LifelineUK"]["AwardByVariableAND"], run.flags),
                             supplied and not loss)

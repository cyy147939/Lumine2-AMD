"""Resolve model clicks and verified foreground quest interactions on the game HUD."""
import struct
import time
import zlib
from time import perf_counter

import game_window as windows
from .harbor_questions import LABELS as HARBOR_LABELS, locate_harbor_question
from .port_prompt import locate_selected_prompt
from .quest_anchor import frame_rows, is_quest_dialogue, locate_quest, locate_quest_interaction, same_quest
from .quest_policy import QuestPolicy
from .quest_rewards import LABELS as REWARD_LABELS, locate_quest_reward
from .reading_panel import locate_reading_dismiss
from .return_signin import LABELS as RETURN_LABELS, ORDER as RETURN_ORDER, locate_return_panel
from .route_choice import locate_route_choice
from .dock_position import at_boarding_pier
from .stele_objective import DESCRIPTION as STELE_DESCRIPTION, stele_zero_visible


def scene_sample(image):
    """Sample the game world, away from both task panels, to reject camera motion."""
    try:
        decoded = frame_rows(image, 518)
    except (ValueError, struct.error, zlib.error):
        return None
    if decoded is None:
        return None
    width, height, rows = decoded
    sample = []
    for y in range(204, 514, 50):
        cy = round(y * height / 720)
        for x in range(344, 995, 50):
            cx = round(x * width / 1280)
            pixels = [rows[cy+dy][3*(cx+dx):3*(cx+dx)+3]
                      for dy in (-2, 0, 2) for dx in (-2, 0, 2)]
            sample.append(tuple(sum(values)//len(pixels) for values in zip(*pixels)))
    return sample


def still_scene(first, current):
    if not first or not current or len(first) != len(current):
        return False
    differences = [max(abs(a-b) for a, b in zip(p, q)) for p, q in zip(first, current)]
    return (sum(differences) <= 9 * len(differences)
            and sum(value > 27 for value in differences) <= .09 * len(differences))


_RULES = {"market-office": ("Maritime Trade Office interaction rule", "Maritime Trade Office", 2),
          "inspect-fang-gift": ("Harbor inspection interaction rule", "Harbor inspection", 4),
          "greet-two-masters": ("Hall greeting interaction rule", "Hall greeting", 4),
          "write-wuqing-letter": ("Wuqing main quest letter", "Write a letter", 4),
          "board-fusheng-ferry": ("Fusheng Ferry quest boarding", "Board boat", 2)}


def visible_interaction(image, anchor):
    if not anchor:
        return None
    if anchor[4] == "market-office" and locate_quest_interaction(image, anchor):
        return anchor[4]
    if anchor[4] in ("inspect-fang-gift", "greet-two-masters", "write-wuqing-letter", "board-fusheng-ferry"):
        prompt = locate_selected_prompt(image)
        if prompt and prompt[4] == anchor[4]:
            return anchor[4]
    return None


class QuestTracker:
    def __init__(self, auto_story_routes=False):
        self.policy = QuestPolicy(deployed=True)
        self.last_clicked = None
        self.last_click_time = 0.
        self.last_action = None
        self.candidate = None
        self.candidate_frames = 0
        self.return_candidate = None
        self.return_since = 0.
        self.return_next = 0
        self.return_world_frames = 0
        self.stele_seen = False
        self.used_interactions = set()
        self.letter_since = None
        self.letter_clicked = False
        self.letter_absent_frames = 0
        self.auto_story_routes = auto_story_routes
        self.harbor_asked = set()
        self.route_candidate = None
        self.route_since = 0.
        self.route_sent = False
        self.route_absent_frames = 0
        self.reward_candidate = None
        self.reward_since = 0.
        self.reward_sent = set()
        self.reward_absent_frames = 0
        self._reset_interaction()

    @property
    def goal(self):
        return self.policy.goal

    def _reset_interaction(self):
        self.interaction = None
        self.first_scene = None
        self.first_at_pier = False
        self.still_since = 0.
        self.still_frames = 0

    def close(self):
        self.policy.close()

    def invalidate_observations(self):
        """A gap breaks continuous-frame evidence, while already dispatched actions stay consumed."""
        self._reset_interaction()
        self.return_candidate = None
        self.return_world_frames = 0
        self.stele_seen = False
        self.candidate = self.letter_since = self.route_candidate = None
        self.candidate_frames = self.letter_absent_frames = self.route_absent_frames = 0
        self.route_since = 0.
        self.reward_candidate = None
        self.reward_absent_frames = 0

    def plan(self, image):
        started = perf_counter()
        panel = locate_return_panel(image)
        if panel:
            previous = self.return_candidate
            self.invalidate_observations()
            self.return_candidate = panel
            if previous != panel:
                self.return_since = time.monotonic()
            stage = panel[4]
            proposal = {"mode": "quest_tracker", "decision": "WAIT", "action": "WAIT",
                        "source": "return_recovery", "point": None, "signature": stage,
                        "foregroundOnly": True, "ruleLabel": RETURN_LABELS[stage]}
            if self.return_next >= len(RETURN_ORDER) or RETURN_ORDER[self.return_next] != stage:
                proposal["reason"] = "Current activity panel is outside the verified return sequence, Waiting for interface change"
            elif previous != panel or time.monotonic()-self.return_since < 1.2:
                proposal["reason"] = "Rechecking" + RETURN_LABELS[stage]
            else:
                proposal.update(action="LB", decision="LB", point=list(panel[:2]),
                                frame_size=list(panel[2:4]), reason=RETURN_LABELS[stage])
            return proposal, perf_counter() - started
        self.return_candidate = None
        anchor = locate_quest(image)
        if self.return_next:
            self.return_world_frames = self.return_world_frames + 1 if anchor else 0
            if self.return_world_frames >= 3:
                self.return_next = self.return_world_frames = 0
            elif self.return_next < len(RETURN_ORDER):
                self.stele_seen = False
                return {"mode": "quest_tracker", "decision": "WAIT", "action": "WAIT",
                        "source": "return_recovery", "point": None,
                        "reason": "Waiting for a verified return panel or three consecutive quest frames"}, perf_counter() - started
        reward = locate_quest_reward(image) if anchor is None else None
        dismiss = locate_reading_dismiss(image) if not (anchor or reward) else None
        route = self._locate_route(image) if not (anchor or reward or dismiss) else None
        dialogue = not (anchor or reward or dismiss or route) and is_quest_dialogue(image)
        stele = not (anchor or reward or dismiss or route or dialogue) and stele_zero_visible(image)
        if stele and self.stele_seen:
            return {"mode": "quest_tracker", "decision": "WAIT", "action": "WAIT",
                    "source": "stele_observation", "point": None, "reason": STELE_DESCRIPTION}, perf_counter()-started
        self.stele_seen = stele
        decision, seconds = self.policy.decide(image)
        proposal = {"mode": "quest_tracker", "decision": decision, "action": "WAIT",
                    "source": "model", "point": None}
        if reward:
            self._reset_interaction()
            self.candidate = self.letter_since = self.route_candidate = None
            self.candidate_frames = self.letter_absent_frames = self.route_absent_frames = 0
            self.reward_absent_frames = 0
            self._reward_plan(reward, proposal)
            return proposal, seconds
        self.reward_candidate = None
        if dismiss:
            self.reward_absent_frames = 0
            self._reset_interaction()
            self.route_candidate = None
            self.candidate = None
            self.candidate_frames = self.letter_absent_frames = 0
            now = time.monotonic()
            if self.letter_since is None:
                self.letter_since = now
            proposal.update(source="verified_rule", ruleLabel="Dismiss single-page letter", signature=dismiss[4])
            if self.letter_clicked:
                proposal["reason"] = "Clicked outside the letter, Waiting to return to game"
            elif now - self.letter_since < 3.0:
                proposal["reason"] = "Reading single-page letter"
            else:
                proposal.update(action="LB", point=list(dismiss[:2]), frame_size=list(dismiss[2:4]),
                                reason="Dismiss hint and single-page number detected, Click outside the letter")
            return proposal, seconds
        self.letter_since = None
        if self.reward_sent:
            self.reward_absent_frames = self.reward_absent_frames + 1 if anchor or dialogue else 0
            if self.reward_absent_frames >= 3:
                self.reward_sent.clear()
        if self.letter_clicked:
            if anchor is not None or dialogue:
                self.letter_absent_frames += 1
                if self.letter_absent_frames >= 3:
                    self.letter_clicked = False
            else:
                self.letter_absent_frames = 0
        if route is None:
            self.route_candidate = None
            if self.route_sent:
                self.route_absent_frames = self.route_absent_frames + 1 if anchor or dialogue else 0
                if self.route_absent_frames >= 3:
                    self.route_sent = False
        interaction = visible_interaction(image, anchor)
        if interaction:
            self._interaction_plan(image, anchor, proposal, interaction)
            return proposal, seconds
        self._reset_interaction()
        if anchor is None:
            self.candidate = None
            self.candidate_frames = 0
            if route:
                self._route_plan(route, proposal)
            else:
                proposal["reason"] = "Cutscene playing" if dialogue else "Main quest heading and objective not matched"
            return proposal, seconds
        x, y, width, height, signature = anchor
        if self.candidate is not None and same_quest(signature, self.candidate):
            self.candidate_frames += 1
        else:
            self.candidate = signature
            self.candidate_frames = 1
        if decision != "LB":
            reason = "Model chose to wait" if decision == "WAIT" else "Model abstained"
        elif self.last_clicked is not None and same_quest(signature, self.last_clicked):
            reason = "Current objective already clicked, Waiting for quest change"
        elif (self.last_clicked is not None
              and time.monotonic() - self.last_click_time < (4. if self.last_action == "F" else 20.)):
            reason = "Waiting for the previous navigation action"
        elif self.last_clicked is not None and self.candidate_frames < 2:
            reason = "Waiting to recheck new quest text"
        else:
            reason = "Match main quest text"
            proposal.update(action="LB", point=[x, y], frame_size=[width, height], signature=signature)
        proposal["reason"] = reason
        return proposal, seconds

    def _reward_plan(self, reward, proposal):
        stage = reward[4]
        now = time.monotonic()
        if reward != self.reward_candidate:
            self.reward_candidate, self.reward_since = reward, now
        proposal.update(source="verified_rule", ruleLabel=REWARD_LABELS[stage], signature=stage)
        if stage in self.reward_sent:
            proposal["reason"] = "Clicked the blank area, Waiting for result panel transition"
        elif now - self.reward_since < 1.5:
            proposal["reason"] = "Checking quest result hint and blank target"
        else:
            proposal.update(action="LB", point=list(reward[:2]), frame_size=list(reward[2:4]),
                            reason=REWARD_LABELS[stage] + ", Click the verified blank area")

    def _locate_route(self, image):
        return locate_route_choice(image) or locate_harbor_question(image, self.harbor_asked)

    def _route_plan(self, route, proposal):
        self.route_absent_frames = 0
        harbor_label = HARBOR_LABELS.get(route[4])
        if harbor_label:
            proposal["foregroundOnly"] = True
        if not self.auto_story_routes:
            proposal["reason"] = ("Waiting for a Zhenhai Bay question choice" if harbor_label else
                                  "Choose a story route: Travel to Mirage Dragon Island with Fang Chengyi, or travel to Jingtian Pavilion with Zhuiming"
                                  if route[4] == "story-route:fang-chengyi" else "Choose a story route")
            return
        now = time.monotonic()
        if self.route_candidate != route:
            self.route_candidate, self.route_since = route, now
        proposal.update(source="verified_rule", ruleLabel="Story route selection", signature=route[4])
        if self.route_sent:
            proposal["reason"] = "Story route selected, Waiting for story branch"
        elif now - self.route_since < 2.0:
            proposal["reason"] = "Checking story route options"
        else:
            reason = ("Select[" + harbor_label + "]" if harbor_label else
                      "Travel to Mirage Dragon Island with Fang Chengyi" if route[4] == "story-route:fang-chengyi"
                      else "Choose the verified left story branch")
            proposal.update(action="LB", point=list(route[:2]), frame_size=list(route[2:4]), reason=reason)

    def _interaction_plan(self, image, anchor, proposal, interaction):
        label, target, _ = _RULES[interaction]
        proposal.update(source="verified_rule", ruleLabel=label, signature=interaction)
        if interaction in self.used_interactions:
            proposal["reason"] = f"Pressed F Completed{target}Input, Waiting for main quest objective change"
            return
        if proposal["decision"] not in ("LB", "WAIT"):
            self._reset_interaction()
            proposal["reason"] = f"Model abstained, Defer{target}Interact"
            return
        now = time.monotonic()
        current = scene_sample(image)
        pier = interaction == "board-fusheng-ferry" and at_boarding_pier(image)
        if interaction != self.interaction or not (still_scene(self.first_scene, current) or (self.first_at_pier and pier)):
            self.interaction = interaction
            self.first_scene = current
            self.first_at_pier = pier
            self.still_since = now
            self.still_frames = 1
        else:
            self.still_frames += 1
        if (self.still_frames < 3 or now-self.still_since < 2.
                or (self.last_clicked is not None and now-self.last_click_time < 4.)):
            proposal["reason"] = f"Recognized{target}Quest and F Hint, Waiting for consecutive stationary frames"
            return
        proposal.update(action="F", frame_size=list(anchor[2:4]),
                        reason=f"Reviewed{target}Main quest objective, Selected F Hint and stationary frame")

    def confirm(self, hwnd, proposal, io=windows):
        try:
            image = io.capture(hwnd)
        except RuntimeError:
            self._reset_interaction()
            self.letter_since = None
            self.route_candidate = None
            self.reward_candidate = None
            raise
        stage = proposal.get("signature")
        if isinstance(stage, str) and stage in RETURN_LABELS:
            expected = (*proposal["point"], *proposal["frame_size"], stage)
            current = locate_return_panel(image)
            if (self.return_next >= len(RETURN_ORDER) or RETURN_ORDER[self.return_next] != stage
                    or current != expected or self.return_candidate != expected):
                self.return_candidate = None
                proposal.update(action="WAIT", point=None, reason="Return panel or verified target changed")
            return
        if isinstance(stage, str) and stage in REWARD_LABELS:
            current = locate_quest_reward(image)
            expected = (*proposal["point"], *proposal["frame_size"], stage)
            if current != expected or self.reward_candidate != expected or stage in self.reward_sent:
                self.reward_candidate = None
                proposal.update(action="WAIT", point=None, reason="Result panel or blank target changed")
            return
        if proposal.get("ruleLabel") == "Story route selection":
            current = self._locate_route(image)
            if (not self.auto_story_routes or self.route_sent or current is None
                    or current != self.route_candidate or current[4] != proposal["signature"]
                    or list(current[:2]) != proposal["point"] or list(current[2:4]) != proposal["frame_size"]):
                self.route_candidate = None
                proposal.update(action="WAIT", point=None, reason="Story options changed, Recheck")
            return
        if proposal.get("signature") == "reading-panel-dismiss":
            current = locate_reading_dismiss(image)
            if (self.letter_clicked or self.letter_since is None or current is None
                    or list(current[2:4]) != proposal["frame_size"]
                    or list(current[:2]) != proposal["point"]):
                self.letter_since = None
                proposal.update(action="WAIT", point=None, reason="Letter or dismiss target changed")
            return
        anchor = locate_quest(image)
        if proposal["action"] == "F":
            requested = proposal["signature"]
            if (requested != self.interaction or requested in self.used_interactions
                    or anchor is None or list(anchor[2:4]) != proposal["frame_size"]
                    or visible_interaction(image, anchor) != requested
                    or not (still_scene(self.first_scene, scene_sample(image))
                            or (requested == "board-fusheng-ferry" and self.first_at_pier and at_boarding_pier(image)))):
                self._reset_interaction()
                proposal.update(action="WAIT", reason="On recheck, main quest, Selected F Hint or stationary frame changed")
            return
        if (anchor is None or proposal["frame_size"] != list(anchor[2:4])
                or not same_quest(proposal["signature"], anchor[4])):
            proposal.update(action="WAIT", point=None, reason="Quest changed or disappeared during recheck")
        else:
            proposal["point"] = list(anchor[:2])
            proposal["signature"] = anchor[4]

    def dispatch(self, hwnd, proposal, stopped, io=windows):
        if proposal["action"] == "F":
            requested = proposal["signature"]
            if requested != self.interaction or requested in self.used_interactions:
                raise RuntimeError("Interaction expired or already sent")
            # A partial send can still press F; consume the rule before dispatch.
            self.used_interactions.add(requested)
            hold = _RULES[requested][2]
            slices = [["F"] if i < hold else [] for i in range(6)]
            try:
                io.apply_action(hwnd, 0, 0, 0, slices, stopped)
            except RuntimeError as exc:
                if getattr(exc, "possibly_sent", True) is False:
                    self.used_interactions.discard(requested)
                raise
        elif proposal["action"] == "LB":
            stage = proposal.get("signature")
            if isinstance(stage, str) and stage in RETURN_LABELS:
                expected = (*proposal["point"], *proposal["frame_size"], stage)
                if (self.return_next >= len(RETURN_ORDER) or RETURN_ORDER[self.return_next] != stage
                        or self.return_candidate != expected):
                    raise RuntimeError("Return action expired or already sent")
                if stopped():
                    raise windows.FrameUnavailable("Game stopped or focus changed")
                self.return_next += 1
                try:
                    io.click_capture_point(hwnd, *proposal["point"], *proposal["frame_size"], stopped)
                except RuntimeError as exc:
                    if getattr(exc, "possibly_sent", True) is False:
                        self.return_next -= 1
                    raise
                return
            if isinstance(stage, str) and stage in REWARD_LABELS:
                if (stage in self.reward_sent
                        or self.reward_candidate != (*proposal["point"], *proposal["frame_size"], stage)):
                    raise RuntimeError("Quest result changed or was already clicked")
                self.reward_sent.add(stage)
                try:
                    io.click_capture_point(hwnd, *proposal["point"], *proposal["frame_size"], stopped)
                except RuntimeError as exc:
                    if getattr(exc, "possibly_sent", True) is False:
                        self.reward_sent.discard(stage)
                    raise
                return
            if proposal.get("ruleLabel") == "Story route selection":
                if (not self.auto_story_routes or self.route_sent or not self.route_candidate
                        or self.route_candidate[4] != proposal["signature"]):
                    raise RuntimeError("Story route selected or options changed")
                if stopped():
                    raise windows.FrameUnavailable("Game stopped or focus changed")
                self.route_sent = True
                try:
                    io.click_capture_point(hwnd, *proposal["point"], *proposal["frame_size"], stopped)
                except RuntimeError as exc:
                    self.route_sent = getattr(exc, "possibly_sent", True)
                    raise
                finally:
                    if self.route_sent and stage in HARBOR_LABELS:
                        self.harbor_asked.add(stage)
                return
            if proposal.get("signature") == "reading-panel-dismiss":
                if self.letter_clicked or self.letter_since is None:
                    raise RuntimeError("Letter closed or frame changed")
                self.letter_clicked = True
                try:
                    io.click_capture_point(hwnd, *proposal["point"], *proposal["frame_size"], stopped)
                except RuntimeError as exc:
                    self.letter_clicked = getattr(exc, "possibly_sent", True)
                    raise
                return
            try:
                io.click_capture_point(hwnd, *proposal["point"], *proposal["frame_size"], stopped)
            except RuntimeError as exc:
                if getattr(exc, "possibly_sent", False):
                    self.last_clicked, self.last_action = proposal["signature"], "LB"
                    self.last_click_time = time.monotonic()
                raise
        else:
            raise ValueError("No main quest action to send")
        self.last_clicked = proposal["signature"]
        self.last_action = proposal["action"]
        self.last_click_time = time.monotonic()

import argparse
from collections import deque

from agent import Agent
from console import PygameApp
from definitions import DIRECTIONS, VECTORS
from utils import load_config


class MyAgent(Agent):

    def __init__(self):
        super(MyAgent, self).__init__()


    def reset(self):
        super(MyAgent, self).reset()
        self.position = (0, 0)
        self.facing = "E"
        self.start = (0, 0)
        self.has_gold = False
        self.arrow_available = True
        self.wumpus_dead = False

        self.visited = {self.position}
        self.safe = {self.position}
        self.walls = set()
        self.percepts = {}
        self.plan = deque()
        self.risky_moves_tried = set()
        self.retried_risky_frontier = False

    def act(self):
        if self.last_senses is None:
            return self.remember_action("NO_ACTION")

        if self.last_senses["Glimmer"] and not self.has_gold:
            return self.remember_action("GRAB")

        if self.has_gold:
            if self.position == self.start:
                return self.remember_action("EXIT")
            return self.remember_action(self._action_towards(self.start))

        if self.plan:
            return self.remember_action(self.plan.popleft())

        target = self._nearest_unvisited_safe_cell()
        if target is not None:
            self.plan = deque(self._actions_for_path(self._path_to(target)))
            if self.plan:
                return self.remember_action(self.plan.popleft())

        action = self._shoot_confirmed_wumpus()
        if action is not None:
            return self.remember_action(action)

        action = self._least_risky_frontier_action()
        if action is not None:
            return self.remember_action(action)

        if not self.has_gold and not self.retried_risky_frontier:
            self.retried_risky_frontier = True
            self.risky_moves_tried.clear()
            action = self._least_risky_frontier_action()
            if action is not None:
                return self.remember_action(action)

        if self.position == self.start:
            return self.remember_action("EXIT")
        return self.remember_action(self._action_towards(self.start))

    def update(self, senses):
        super(MyAgent, self).update(senses)
        self._apply_previous_action_result(senses)
        if senses["Scream"]:
            self.wumpus_dead = True

        self.visited.add(self.position)
        self.safe.add(self.position)
        self.percepts[self.position] = dict(senses)
        self._mark_obviously_safe_neighbours(senses)

        if self.last_action == "GRAB" and not senses["Glimmer"]:
            self.has_gold = True

    def _apply_previous_action_result(self, senses):
        if self.last_action == "LEFT":
            self.facing = self._turn_left(self.facing)
        elif self.last_action == "RIGHT":
            self.facing = self._turn_right(self.facing)
        elif self.last_action == "FORWARD":
            next_cell = self._front_cell()
            if senses["Bump"]:
                self.walls.add(next_cell)
                self.safe.discard(next_cell)
            else:
                self.position = next_cell
                self.safe.add(self.position)
        elif self.last_action == "SHOOT":
            self.arrow_available = False

    def _mark_obviously_safe_neighbours(self, senses):
        no_pit_nearby = not senses["Breeze"]
        no_living_wumpus_nearby = (not senses["Stench"]) or self.wumpus_dead
        if no_pit_nearby and no_living_wumpus_nearby:
            for cell in self._neighbours(self.position):
                if cell not in self.walls:
                    self.safe.add(cell)

    def _nearest_unvisited_safe_cell(self):
        best_path = None
        for cell in self.safe:
            if cell in self.visited or cell in self.walls:
                continue
            path = self._path_to(cell)
            if path is not None and (best_path is None or len(path) < len(best_path)):
                best_path = path
        if best_path:
            return best_path[-1]
        return None

    def _path_to(self, target):
        if target == self.position:
            return []

        queue = deque([(self.position, [])])
        seen = {self.position}
        while queue:
            cell, path = queue.popleft()
            for neighbour in self._neighbours(cell):
                if neighbour in seen or neighbour in self.walls or neighbour not in self.safe:
                    continue
                new_path = path + [neighbour]
                if neighbour == target:
                    return new_path
                seen.add(neighbour)
                queue.append((neighbour, new_path))
        return None

    def _action_towards(self, target):
        path = self._path_to(target)
        if not path:
            return "NO_ACTION"
        actions = self._actions_for_path(path)
        if not actions:
            return "NO_ACTION"
        self.plan = deque(actions[1:])
        return actions[0]

    def _actions_for_path(self, path):
        actions = []
        simulated_position = self.position
        simulated_facing = self.facing

        for next_cell in path:
            needed_facing = self._direction_between(simulated_position, next_cell)
            turn_actions, simulated_facing = self._turn_actions(simulated_facing, needed_facing)
            actions.extend(turn_actions)
            actions.append("FORWARD")
            simulated_position = next_cell

        return actions

    def _least_risky_frontier_action(self):
        options = []
        prefer_current_heading = (
            self.position == self.start
            and len(self.visited) == 1
            and self.percepts.get(self.position, {}).get("Breeze")
            and self.percepts.get(self.position, {}).get("Stench")
        )
        for cell in self.visited:
            path = self._path_to(cell)
            if path is None:
                continue
            for neighbour in self._neighbours(cell):
                if neighbour in self.safe or neighbour in self.walls or neighbour in self.risky_moves_tried:
                    continue
                risk = self._risk_score(neighbour)
                actions = self._actions_for_path(path + [neighbour])
                if self.arrow_available and self._has_stench_risk(neighbour) and actions[-1] == "FORWARD":
                    actions = actions[:-1] + ["SHOOT", "FORWARD"]
                if prefer_current_heading:
                    tie_break = (len(actions), self._turn_penalty(actions), cell, neighbour)
                else:
                    tie_break = (len(path), cell, neighbour)
                options.append((risk, tie_break, neighbour, actions))

        if not options:
            return None

        _, _, risky_cell, actions = min(options)
        self.risky_moves_tried.add(risky_cell)
        self.plan = deque(actions[1:])
        return actions[0] if actions else None

    def _turn_penalty(self, actions):
        turns = {"LEFT", "RIGHT"}
        return sum(1 for action in actions if action in turns)

    def _has_stench_risk(self, cell):
        return any(
            percept["Stench"] and not self.wumpus_dead
            for neighbour in self._neighbours(cell)
            for percept in [self.percepts.get(neighbour)]
            if percept
        )

    def _risk_score(self, cell):
        risk = 0
        for neighbour in self._neighbours(cell):
            percept = self.percepts.get(neighbour)
            if not percept:
                continue
            if percept["Breeze"]:
                risk += 3
            if percept["Stench"] and not self.wumpus_dead:
                risk += 2
        return risk

    def _shoot_confirmed_wumpus(self):
        if not self.arrow_available or self.wumpus_dead:
            return None

        candidates = None
        for cell, percept in self.percepts.items():
            if not percept["Stench"]:
                continue
            local_candidates = {
                neighbour
                for neighbour in self._neighbours(cell)
                if neighbour not in self.safe and neighbour not in self.walls
            }
            candidates = local_candidates if candidates is None else candidates & local_candidates

        if not candidates or len(candidates) != 1:
            return None

        wumpus_cell = next(iter(candidates))
        if wumpus_cell not in self._neighbours(self.position):
            return None
        needed_facing = self._direction_between(self.position, wumpus_cell)
        if self.facing == needed_facing:
            return "SHOOT"
        turn_actions, _ = self._turn_actions(self.facing, needed_facing)
        self.plan = deque(turn_actions[1:] + ["SHOOT"])
        return turn_actions[0] if turn_actions else "SHOOT"

    def _front_cell(self):
        row_change, col_change = VECTORS[self.facing]
        return (self.position[0] + row_change, self.position[1] + col_change)

    def _neighbours(self, cell):
        row, col = cell
        for row_change, col_change in VECTORS.values():
            yield (row + row_change, col + col_change)

    def _direction_between(self, current, target):
        row_change = target[0] - current[0]
        col_change = target[1] - current[1]
        for direction, vector in VECTORS.items():
            if vector == (row_change, col_change):
                return direction
        raise ValueError(f"Cells are not adjacent: {current}, {target}")

    def _turn_actions(self, current, target):
        current_index = DIRECTIONS.index(current)
        target_index = DIRECTIONS.index(target)
        right_turns = (target_index - current_index) % 4
        left_turns = (current_index - target_index) % 4

        if right_turns <= left_turns:
            return ["RIGHT"] * right_turns, target
        return ["LEFT"] * left_turns, target

    def _turn_left(self, direction):
        return DIRECTIONS[(DIRECTIONS.index(direction) - 1) % 4]

    def _turn_right(self, direction):
        return DIRECTIONS[(DIRECTIONS.index(direction) + 1) % 4]

def parse_args():
    """Read command-line options for launching the logic-agent emulator."""
    parser = argparse.ArgumentParser(description="Run Wumpus World with the logic agent.")
    parser.add_argument("--config", default="game_config.yaml", help="YAML config file for game parameters.")
    parser.add_argument("--cave", default="empty", help="Named cave profile from the YAML config.")
    parser.add_argument("--show-window", default="true", help="Override emulator.show_window from the config.")
    parser.add_argument("--seed", help="Override cave.seed from the config with an integer.")
    return parser.parse_args()


def main():
    """Create a MyAgent and launch the pygame emulator in auto-play mode."""
    args = parse_args()

    agent = MyAgent()
    config = load_config(args.config, cave_name=args.cave, show_window=args.show_window, seed=args.seed)
    PygameApp(agent=agent, config=config).run()

if __name__ == "__main__":
    main()

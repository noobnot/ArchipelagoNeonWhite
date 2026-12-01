# pyright: reportUnannotatedClassAttribute=false
# pyright: reportMatchNotExhaustive=false
# ruff: noqa: RUF012

import base64
import itertools
import json
import zlib
from collections import Counter
from collections.abc import Callable
from functools import reduce
from operator import or_
from typing import TYPE_CHECKING, Any, ClassVar

from BaseClasses import (
    CollectionRule,
    Item,
    ItemClassification,
    Location,
    MultiWorld,
    Region,
    Tutorial,
)
from Options import Option, OptionError
from rule_builder.rules import Has, Rule

from worlds.AutoWorld import WebWorld, World

from . import data
from .info import LEVEL_INFO, MISSION_INFO, CardAbilityFlags, MissionInfo
from .items import NWItem, get_items_from_category, nw_item_groups, nw_items
from .locations import (
    checks_in_sets_lvl,
    neon_white_get_locations,
)

#from .Locations import PTLocation, pt_locations, pt_location_groups
from .options import (
    CardTypes,
    ExecutionDifficulty,
    Goal,
    KnowledgeDifficulty,
    MissionUnlockMethod,
    NeonWhiteOptions,
    option_groups,
)
from .regions import create_regions, level_rando
from .rules import (
    LevelReqRule,
    LevelRequirementSet,
    Medal,
    get_mission_rank_required,
    import_json_to_data,
    set_rules,
)


class NeonWhiteWeb(WebWorld):
    setup_en = Tutorial(
        "Multiworld Setup Guide",
        "A guide to setting up Neon White integration for Archipelago multiworld games.",
        "English",
        "setup_en.md",
        "setup/en",
        ["Badhamknibbs", "stxticOVFL"]
    )

    tutorials = [setup_en]
    theme = "partyTime"
    bug_report_page = "https://github.com/Badhamknibbs/ArchipelagoNeonWhite/issues"

    option_groups = option_groups

class NeonWhiteWorld(World):
    """
    Neon White is a speedrunning FPS puzzle platformer made by freaks for freaks.
    Rush through a series of levels making smart use of your restricted cards to clear heaven of demons.
    """

    game = "Neon White"
    origin_region_name = "Central Heaven"
    options: NeonWhiteOptions  # pyright: ignore[reportIncompatibleVariableOverride]
    options_dataclass = NeonWhiteOptions
    web = NeonWhiteWeb()

    item_name_to_id = {name: data.id for name, data in nw_items.items()}

    location_name_to_id = neon_white_get_locations()

    item_name_groups = nw_item_groups
    location_name_groups = checks_in_sets_lvl

    requirements: ClassVar[dict[tuple[int, int], LevelRequirementSet]] = {}

    logic_json: Any = None

    ut_can_gen_without_yaml = True
    glitches_item_name = "Master Logic"

    def __init__(self, multiworld: MultiWorld, player: int):
        super().__init__(multiworld, player)

        self.ordered_levels: list[str] = []   # Post-rando level list, to be split into missions every 11 levels
        self.ranks_required: int = 0
        self.use_levels: bool = False

        self.requirement: LevelRequirementSet

        self.missions: tuple[MissionInfo, ...] = ()
        self.missions_vanilla: tuple[MissionInfo, ...] = ()

        self.get_prefix: Callable[[str], str] = lambda _: ""

        self.hint_data: dict[int, str] = {}

    def generate_early(self) -> None:
        if not self.player_name.isascii():
            raise OptionError("Neon White yaml's slot name has invalid character(s).")
        if not all(x in nw_item_groups["Filler"] for x in self.options.filler_weights):
            raise OptionError("Non-filler in filler_weights")
        if len(self.options.medal_select.value) < 2:
            raise OptionError("Not enough medals selected")

        ut_regen = getattr(self.multiworld, "re_gen_passthrough", {})
        if (self.game in ut_regen):
            ut_regen: dict[str, Any] = ut_regen[self.game]
            self.ordered_levels = ut_regen["levels"]
            self.ranks_required = ut_regen.get("rank_requirement", 0)
            self.global_cards = CardAbilityFlags(ut_regen.get("global_cards_flags", 0))

            # from the UT docs (sorry mario sunshine)
            for key, value in ut_regen.items():
                opt: Option | None = getattr(self.options, key, None)
                if opt is not None:
                    setattr(self.options, key, opt.from_any(value))

        self.medals = sorted([Medal(x) for x in self.options.medal_select])
        self.medalmax = max(self.medals)

        self.missions_vanilla = tuple([i for i in MISSION_INFO.values() if self.options.sidequests or not i.sidequest])
        self.use_levels = self.options.unlock_method.value == MissionUnlockMethod.option_levels

        match self.options.card_types.value:
            case CardTypes.option_ingame_missions:
                self.get_prefix = self._prefix_vanill
            case CardTypes.option_generated_missions:
                self.get_prefix = self._prefix_genert

        req_select = (self.options.difficulty_knowledge.value, self.options.difficulty_execution.value)

        if not NeonWhiteWorld.logic_json:
            from importlib.resources import files
            file = files(data).joinpath("nw_cr.json").open()
            NeonWhiteWorld.logic_json = json.loads(file.read())

        if (req_select not in NeonWhiteWorld.requirements):
            NeonWhiteWorld.requirements[req_select] = import_json_to_data(self,
                self.options.difficulty_knowledge.value, self.options.difficulty_execution.value)

        self.requirement = NeonWhiteWorld.requirements[req_select]

        if (self.options.difficulty_execution.value <= ExecutionDifficulty.option_casual):
            self.multiworld.push_precollected(self.create_item("Katana"))

        if not ut_regen:
            self.global_cards = CardAbilityFlags.FistOnly
            prec = self.multiworld.precollected_items[self.player]

            if (self.options.card_types != CardTypes.option_global):
                gcardset = set(get_items_from_category("Global Card"))
                mygcards = self.options.global_cards.value

                for item in prec:
                    if item.name in gcardset:
                        mygcards.add(item.name)

                csfold = {x.casefold(): x for x in get_items_from_category("Global Card")}

                for card in mygcards:
                    self.global_cards |= CardAbilityFlags(1 << (nw_items[csfold[card.casefold()]].id % 100 - 1))
        else:
            req_select = (KnowledgeDifficulty.option_master, ExecutionDifficulty.option_master)
            if (req_select not in NeonWhiteWorld.requirements):
                NeonWhiteWorld.requirements[req_select] = import_json_to_data(self,
                    KnowledgeDifficulty.option_master, ExecutionDifficulty.option_master)
            mmlogic = NeonWhiteWorld.requirements[req_select].rules

            for level, rules in self.requirement.rules.items():
                for i, rule in enumerate(rules):
                    glitch = mmlogic[level][i] # the game's mostly abt it these days
                    if rule is not glitch:
                        rule._utglitched = glitch

    def create_item(self, name: str, force_useful: bool = False) -> NWItem:
        classific = ItemClassification.useful if force_useful else nw_items[name].classification
        return NWItem(name, classific, nw_items[name].id, self.player)

    def create_regions(self):
        # create levels and missions

        if self.use_levels:
            self.missions = self.missions_vanilla
            create_regions(self.multiworld, self, self.options)

        if not self.ordered_levels:
            total_level_count = 0

            prec = self.multiworld.precollected_items[self.player]
            starters = set[str]()
            early = list[tuple[str, int]]()

            for item in prec:
                if "Card" in nw_items[item.name].category:
                    starters.add(item.name)

            global_filter = self.global_cards.to_set() | starters

            levels: dict[str, set[str]] = {}
            for level in itertools.chain.from_iterable([x.levels for x in self.missions_vanilla]):
                total_level_count += 1
                if level.name == "Absolution":
                    continue
                fistonly = 0
                reqset = set[str]()

                if level.sidequest:
                    reqset = self.requirement.get_useful_items(self, level.name, self.medalmax)
                    if not reqset:
                        fistonly = 1
                else:
                    for medal in self.medals:
                        items4m = self.requirement.get_useful_items(self, level.name, medal) - starters
                        if not items4m:
                            fistonly += 1
                        else:
                            reqset |= items4m

                    if self.options.gifts and not level.giftless:
                        items4m = self.requirement.get_useful_items(self, level.name, Medal.Gift) - starters
                        if not items4m:
                            fistonly += 1
                        else:
                            reqset |= items4m

                levels[level.name] = reqset
                if fistonly:
                    early.append((level.name, fistonly))

            # preshuffle that shit
            litems = list(levels.items())
            self.random.shuffle(litems)
            levels = dict(litems)
        else:
            total_level_count = len(self.ordered_levels)

        if not self.use_levels:
            mission_count = self.options.mission_count.value
            levels_norm = total_level_count // mission_count
            offset = mission_count - (total_level_count % mission_count)

        if TYPE_CHECKING: # AGAIN??
            assert isinstance(mission_count, int)  # pyright: ignore[reportPossiblyUnboundVariable, reportArgumentType]
            assert isinstance(levels_norm, int) # pyright: ignore[reportPossiblyUnboundVariable, reportArgumentType]
            assert isinstance(offset, int) # pyright: ignore[reportPossiblyUnboundVariable, reportArgumentType]

        if not self.ordered_levels:
            cards = set[str]()
            if TYPE_CHECKING: # god
                assert isinstance(starters, set[str])  # pyright: ignore[reportPossiblyUnboundVariable, reportArgumentType]
                assert isinstance(global_filter, set[str]) # pyright: ignore[reportPossiblyUnboundVariable, reportArgumentType]
                assert isinstance(early, list[str]) # pyright: ignore[reportPossiblyUnboundVariable, reportArgumentType]
                assert isinstance(levels, dict[str, set[str]]) # pyright: ignore[reportPossiblyUnboundVariable, reportArgumentType]

            if self.options.unlock_method.value == MissionUnlockMethod.option_missions:
                for i in range(mission_count):
                    level_count = levels_norm
                    if i >= offset:
                        level_count += 1

                    bef = cards.copy()
                    for c in starters:
                        if c.startswith(f"Mission {i + 1}"):
                            cards.add(c.split(' - ')[1])

                    for l in level_rando(self, levels.copy(), cards, level_count):
                        levels.pop(l, None)
                        self.ordered_levels.append(l)

                    cards &= global_filter
                    if bef != cards:
                        diff = cards - bef
                        for l, c in levels.items():
                            if not c.isdisjoint(diff):
                                levels[l] = c - diff
            else:
                self.ordered_levels = list(level_rando(self, levels, cards, total_level_count))

            cutoff = min(self.options.starting_level_count.value, len(early))
            self.random.shuffle(early)

            early = sorted(early, key=lambda x: -x[1])[:cutoff]
            earlyl = [name for name, _ in early]

            self.ordered_levels = earlyl + [x for x in self.ordered_levels if x not in earlyl]

        if self.use_levels:
            earlyl = [x for x in self.ordered_levels[:self.options.starting_level_count.value]]

            for x in earlyl:
                self.multiworld.push_precollected(self.create_item(x))

            return # we're fully done here, rest of the code is missions generation

        missions: list[MissionInfo] = []

        level_total = 0
        for i in range(mission_count):
            level_count = levels_norm
            if i >= offset:
                level_count += 1

            missions.append(
                MissionInfo(
                    tuple(self.ordered_levels[level_total : (level_total + level_count)]),
                    alias=f"Mission {i + 1}"
                )
            )

            level_total += level_count

        self.missions = tuple(missions)
        if self.options.card_types.value == CardTypes.option_generated_missions:
            self.requirement.nuke_cache(self)

        create_regions(self.multiworld, self, self.options)

    def get_filler_rando(self, k: int = 1):
        fillers = self.options.filler_weights.value
        choices = self.random.choices(list(fillers.keys()), weights=list(fillers.values()), k=k)
        genc = choices.count("Generic")
        generics = [x for x in sorted(nw_item_groups["Filler"]) if nw_items[x].id % 100 < 50]
        return [x for x in choices if x != "Generic"] + self.random.choices(generics, k=genc)

    def create_items(self):
        itempool: list[Item] = []
        loc_count = len(self.multiworld.get_unfilled_locations(self.player))  # pyright: ignore[reportArgumentType]

        prog_cards: set[str] = reduce(or_,
            [self.requirement.get_useful_items(self, l.name, None)
                for l in itertools.chain.from_iterable([m.levels for m in self.missions])])

        # Add soul cards
        if self.options.card_types.value == CardTypes.option_global:
            itempool += [self.create_item(card, card not in prog_cards)
                for card in get_items_from_category("Global Card")]
        else:
            missions = self.missions
            if self.options.card_types.value == CardTypes.option_ingame_missions and not self.use_levels:
                missions = self.missions_vanilla

            itempool += [self.create_item(
                CardAbilityFlags.solo_to_string(c), CardAbilityFlags.solo_to_string(c) not in prog_cards)
                for c in self.global_cards]

            for mission in missions:
                itempool += [self.create_item(
                    f"{mission.name or mission.alias} - {CardAbilityFlags.solo_to_string(c)}",
                    f"{mission.name or mission.alias} - {CardAbilityFlags.solo_to_string(c)}" not in prog_cards)
                    for c in mission.cards if c not in self.global_cards]

        prec = self.multiworld.precollected_items[self.player].copy()
        # cleanse once: matters for ranks mode
        for item in itempool.copy():
            if item in prec:
                itempool.remove(item)
                prec.remove(item)

        match self.options.unlock_method.value:
            case MissionUnlockMethod.option_missions:
                # Add a number of mission unlock items equal to the mission count - 1
                itempool += [self.create_item("Mission Unlock") for _ in range(self.options.mission_count.value - 1)]
            case MissionUnlockMethod.option_ranks:
                # Make sure we add the neon ranks that we need
                total_ranks_clamp: int = min(self.options.total_ranks.value, loc_count - len(itempool))

                if not self.ranks_required:
                    self.ranks_required = int(total_ranks_clamp * (self.options.ranks_required_percent.value / 100.0))

                itempool += [self.create_item("Neon Rank", i >= self.ranks_required) for i in range(total_ranks_clamp)]
            case MissionUnlockMethod.option_levels:
                itempool += [self.create_item(x) for x in self.ordered_levels if x not in prec]

        # 2nd cleanse: matters mostly for levels mode
        for item in itempool.copy():
            if item in prec:
                itempool.remove(item)
                prec.remove(item)

        if len(itempool) > loc_count:
            raise OptionError(f"Settings create more items ({len(itempool)}) than there are locations ({loc_count})")

        # print(f"LOCATION COUNT: {loc_count}")
        # print(f"PROG/USEFUL:    {len(itempool)}/{loc_count} - {len(itempool)/loc_count:.2%}")
        # justprog = sum(1 for x in itempool if x.advancement)
        # print(f"JUST PROG:      {justprog}/{loc_count} - {justprog/loc_count:.2%}")
        # print(f"ALL RANKS:      {total_ranks_clamp}/{loc_count} - {total_ranks_clamp/loc_count:.2%}")
        # print(f"NONRANKS:       {len(itempool)-total_ranks_clamp}/{loc_count} - {(len(itempool)-total_ranks_clamp)/loc_count:.2%}")
        # print(f"FILLER:         {loc_count-len(itempool)}/{loc_count} - {(loc_count-len(itempool))/loc_count:.2%}")
        # raise Exception("Whgat fruits this")

        # Fill the rest with filler
        itempool += [self.create_item(x) for x in self.get_filler_rando(k=loc_count - len(itempool))]

        self.multiworld.itempool += itempool

    def get_filler_item_name(self) -> str:
        return self.get_filler_rando()[0]

    def _prefix_vanill(self, level: str):
        mission = next((m for m in self.missions_vanilla if level in m.level_names), None)
        if mission:
            return f"{mission.name or mission.alias} - "
        return ""
    def _prefix_genert(self, level: str):
        mission = next((m for m in self.missions if level in m.level_names), None)
        if mission:
            return f"{mission.name or mission.alias} - "
        return ""

    def set_rules(self):
        set_rules(self, self.options)
        rule: CollectionRule | Rule[NeonWhiteWorld] | None = None
        match self.options.goal.value:
            case Goal.option_3bosses:
                # intentionally fail if no medal select
                # EDIT: already checked in generate_early
                # if len(self.options.medal_select.value) == 0:
                #     raise OptionError("Not enough medals selected")

                postreq = (self.requirement.make_rule("Absolution", self.medalmax) &
                        self.requirement.make_rule("The Third Temple", self.medalmax) &
                        self.requirement.make_rule("The Clocktower", self.medalmax))

                match self.options.unlock_method.value:
                    case MissionUnlockMethod.option_ranks:
                        rule = Has("Neon Rank", self.ranks_required)
                    case MissionUnlockMethod.option_missions:
                        rule = Has("Mission Unlock", self.options.mission_count.value - 1)
                    case MissionUnlockMethod.option_levels:
                        rule = Has("Absolution") & Has("The Third Temple") & Has("The Clocktower")

                rule &= postreq  # pyright: ignore[reportOperatorIssue]/

        if rule is None:
            raise OptionError("End goal not configured")

        self.set_completion_rule(rule)

        # we for sure don't need the region cache anymore
        # let's get it now before we clean up
        for mission in self.missions:
            for level in mission.levels:
                for loc in level.regions[self.player].get_locations():
                    self.hint_data[loc.address] = mission.alias or mission.name
                del level.regions[self.player]
            del mission.regions[self.player]

    @classmethod
    def stage_set_rules(cls, _: MultiWorld):
        # all of the rules have been resolved
        # we don't want to play with them anymore......
        LevelReqRule.nuke_all()

    def fill_hook(self,
            progitempool: list[Item],
            usefulitempool: list[Item],
            filleritempool: list[Item],
            fill_locations: list[Location]):
        # order every item to be as we want it to help fill gen
        # **keeping our items in the same general position across the multiworld**

        # grab all of our items
        indices: list[int]
        items: list[NWItem]

        filtered = [(i, item) for i, item in enumerate(progitempool)
                                if item.player == self.player]
        if not filtered:
            self.requirement.nuke_cache(self)
            return

        indices, items = [[*l] for l in zip(*filtered)]

        def grab(itemname: str):
            i = next(i for (i, item) in enumerate(items) if item.name == itemname)
            return items.pop(i)

        newitems: list[Item] = self.multiworld.precollected_items[self.player].copy()
        precollected = len(newitems)
        done = {x.name for x in newitems}

        if self.use_levels:
            for level in self.ordered_levels:
                level_items = self.requirement.get_useful_items(self, level, None) - done

                done |= level_items
                newitems += [grab(x) for x in sorted(level_items)]
                if level not in done:
                    newitems.append(grab(level))
        else:
            have = sum(x.name ==
                ("Neon Rank" if self.options.unlock_method.value == MissionUnlockMethod.option_ranks
                    else "Mission Unlock")
                for x in newitems)

            # sort all of the card abilities from most to least helpful
            # to try to hint to the fill which should probably go first
            for i, mission in enumerate(self.missions):
                itemcount = Counter(itertools.chain.from_iterable([
                    sorted(self.requirement.get_useful_items(self, l.name, None) - done)
                    for l in mission.levels]))

                done |= itemcount.keys()
                newitems += [grab(itemname) for itemname, _ in itemcount.most_common()]

                # put all the required unlocks ranks after the mission
                if self.options.unlock_method.value == MissionUnlockMethod.option_ranks:
                    req = get_mission_rank_required(self, i + 1)
                    if have < req:
                        newitems += [grab("Neon Rank") for _ in range(req - have)]
                    have = req
                else:
                    if have < i:
                        newitems += [grab("Mission Unlock") for _ in range(i - have)]
                    have = i

        # now copy them over to the prog item pool in our new order

        for i, ind in enumerate(indices):
            progitempool[ind] = newitems[i + precollected]

        # we no longer need the get_useful_items cache, nuke that
        self.requirement.nuke_cache(self)

    @classmethod
    def stage_post_fill(cls, multiworld: MultiWorld):
        # turn the useful neon ranks into prog ones
        # only after they've all been placed

        for item in multiworld.itempool:
            if item.game == "Neon White" and item.name == "Neon Rank":
                item.classification = nw_items["Neon Rank"].classification

    def extend_hint_information(self, hint_data: dict[int, dict[int, str]]):
        hint_data[self.player] = self.hint_data

    def fill_slot_data(self):
        extra: dict[str, Any] = {}  # pyright: ignore[reportExplicitAny]

        dumps = json.dumps([LEVEL_INFO[x].id for x in self.ordered_levels], separators=(",", ":"))

        cpobj = zlib.compressobj(level=9, wbits=-15, memLevel=9)
        encoded_levels = base64.a85encode(cpobj.compress(dumps.encode()) + cpobj.flush()).decode()

        extra["level_order"] = encoded_levels

        if self.options.unlock_method.value == MissionUnlockMethod.option_missions:
            extra["mission_costs"] = list(range(self.options.mission_count))
        elif self.options.unlock_method.value == MissionUnlockMethod.option_ranks:
            extra["mission_costs"] = [
                get_mission_rank_required(self, i + 1)
                    for i in range(self.options.mission_count)
            ]

        options_to_show = [
            "difficulty_knowledge", "difficulty_execution", # "boof_shenanigans",
            "medal_select", "gifts", "sidequests",
            "unlock_method", "goal", "card_types",
            "death_link"]

        if self.options.death_link:
            options_to_show += ["death_link_amn", "death_link_res"]

        if self.options.unlock_method.value == MissionUnlockMethod.option_ranks:
            options_to_show += ["total_ranks"]

        if self.options.card_types.value != CardTypes.option_global:
            extra["global_cards_flags"] = int(self.global_cards)

        return {
            "options": self.options.as_dict(*options_to_show)
        } | extra

    @staticmethod
    def interpret_slot_data(slot_data: dict[str, Any]) -> dict[str, Any]:
        extra: dict[str, Any] = {}  # pyright: ignore[reportExplicitAny]
        unlock = slot_data["options"]["unlock_method"]

        reverse = {l.id: l.name for l in LEVEL_INFO.values()}

        dcobj = zlib.decompressobj(-15)
        decoded = json.loads(dcobj.decompress(base64.a85decode(slot_data["level_order"])) + dcobj.flush())

        extra["levels"] = [reverse[x] for x in decoded]
        if unlock != MissionUnlockMethod.option_levels:
            extra["mission_count"] = len(slot_data["mission_costs"])
            extra["rank_requirement"] = slot_data["mission_costs"][-1]

            if (unlock == MissionUnlockMethod.option_ranks):
                extra["total_ranks"] = slot_data["options"]["total_ranks"]

        cardtypes = slot_data["options"]["card_types"]
        if cardtypes != CardTypes.option_global:
            extra["global_cards_flags"] = slot_data["global_cards_flags"]

        return {
            "unlock_method": unlock,
            "goal": slot_data["options"]["goal"],
            "difficulty_knowledge": slot_data["options"]["difficulty_knowledge"],
            "difficulty_execution": slot_data["options"]["difficulty_execution"],
            # "boof_shenanigans": slot_data["options"]["boof_shenanigans"],
            "medal_select": slot_data["options"]["medal_select"],
            "card_types": cardtypes
        } | extra

    def custom_ut_sort(self, region_label: str, location_label: str) -> str | int:
        # so i realize i could cheat and just do LLLX, where L is level and X is the medal
        # but it just feels more right to do MLLX where M is mission as well
        # so this does do a bit of extra code for a nicer result that could maybe be used later

        medal = self.get_location(location_label).address % 10  # pyright: ignore[reportOptionalOperand]
        level = self.get_region(region_label)
        mission: Region = level.entrances[0].parent_region  # pyright: ignore[reportAssignmentType]

        leveli = next((i for i, e in enumerate(mission.exits)
            if e.connected_region == level))

        missioni = next(i for i, m in enumerate(self.missions)
            if mission.name in {m.alias, m.name})

        total = missioni * 1000 + leveli * 10 + medal
        return total

    tracker_world: ClassVar[dict[str, Any]] = {
        "map_page_folder": "maptracker",
        "item_page_items": "items.json",
        # TODO, remove cards that cant exist in vanilla missions, but UT autoprunes all items and location groups that dont exist, so yey i guess, does ruin the formatting though
        # also couldnt get location groups instead of listing every single item to work, and for some reason didnt like my attempts at loops either without atleast messing up the card order(?) so bloated code here we go (i am very sorry)
        # Global->per vanilla mission-> generated Mission
        # Ignoring level items for now, easier to see ingame (also bloats this bloated mess even more)
        # also this is skipping multiple "required" fields, yet doesnt seem to cause any issue .... yet
        # neon ranks and progressive mission unlocks are consumable
        "item_page_item_layouts": [{ "name": "Global Items", "items": ["Katana","Purify (Fire)","Purify (Discard)","Elevate (Fire)","Elevate (Discard)","Godspeed (Fire)","Godspeed (Discard)","Stomp (Fire)","Stomp (Discard)","Fireball (Fire)","Fireball (Discard)","Dominion (Fire)","Dominion (Discard)","Book of Life","Neon Rank","Mission Unlock"],"orientation": "lr", "cols": 16},
                                   { "name": "Rebirth 1", "items": ["Rebirth - Katana","Rebirth - Purify (Fire)","Rebirth - Purify (Discard)","Rebirth - Elevate (Fire)","Rebirth - Elevate (Discard)","Rebirth - Godspeed (Fire)","Rebirth - Godspeed (Discard)","Rebirth - Stomp (Fire)","Rebirth - Stomp (Discard)","Rebirth - Fireball (Fire)","Rebirth - Fireball (Discard)","Rebirth - Dominion (Fire)","Rebirth - Dominion (Discard)","Rebirth - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Killer Inside 2", "items": ["Killer Inside - Katana","Killer Inside - Purify (Fire)","Killer Inside - Purify (Discard)","Killer Inside - Elevate (Fire)","Killer Inside - Elevate (Discard)","Killer Inside - Godspeed (Fire)","Killer Inside - Godspeed (Discard)","Killer Inside - Stomp (Fire)","Killer Inside - Stomp (Discard)","Killer Inside - Fireball (Fire)","Killer Inside - Fireball (Discard)","Killer Inside - Dominion (Fire)","Killer Inside - Dominion (Discard)","Killer Inside - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Only Shallow 3", "items": ["Only Shallow - Katana","Only Shallow - Purify (Fire)","Only Shallow - Purify (Discard)","Only Shallow - Elevate (Fire)","Only Shallow - Elevate (Discard)","Only Shallow - Godspeed (Fire)","Only Shallow - Godspeed (Discard)","Only Shallow - Stomp (Fire)","Only Shallow - Stomp (Discard)","Only Shallow - Fireball (Fire)","Only Shallow - Fireball (Discard)","Only Shallow - Dominion (Fire)","Only Shallow - Dominion (Discard)","Only Shallow - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "The Old City 4", "items": ["The Old City - Katana","The Old City - Purify (Fire)","The Old City - Purify (Discard)","The Old City - Elevate (Fire)","The Old City - Elevate (Discard)","The Old City - Godspeed (Fire)","The Old City - Godspeed (Discard)","The Old City - Stomp (Fire)","The Old City - Stomp (Discard)","The Old City - Fireball (Fire)","The Old City - Fireball (Discard)","The Old City - Dominion (Fire)","The Old City - Dominion (Discard)","The Old City - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "The Burn That Cures 5", "items": ["The Burn That Cures - Katana","The Burn That Cures - Purify (Fire)","The Burn That Cures - Purify (Discard)","The Burn That Cures - Elevate (Fire)","The Burn That Cures - Elevate (Discard)","The Burn That Cures - Godspeed (Fire)","The Burn That Cures - Godspeed (Discard)","The Burn That Cures - Stomp (Fire)","The Burn That Cures - Stomp (Discard)","The Burn That Cures - Fireball (Fire)","The Burn That Cures - Fireball (Discard)","The Burn That Cures - Dominion (Fire)","The Burn That Cures - Dominion (Discard)","The Burn That Cures - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Covenant 6", "items": ["Covenant - Katana","Covenant - Purify (Fire)","Covenant - Purify (Discard)","Covenant - Elevate (Fire)","Covenant - Elevate (Discard)","Covenant - Godspeed (Fire)","Covenant - Godspeed (Discard)","Covenant - Stomp (Fire)","Covenant - Stomp (Discard)","Covenant - Fireball (Fire)","Covenant - Fireball (Discard)","Covenant - Dominion (Fire)","Covenant - Dominion (Discard)","Covenant - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Reckoning 7", "items": ["Reckoning - Katana","Reckoning - Purify (Fire)","Reckoning - Purify (Discard)","Reckoning - Elevate (Fire)","Reckoning - Elevate (Discard)","Reckoning - Godspeed (Fire)","Reckoning - Godspeed (Discard)","Reckoning - Stomp (Fire)","Reckoning - Stomp (Discard)","Reckoning - Fireball (Fire)","Reckoning - Fireball (Discard)","Reckoning - Dominion (Fire)","Reckoning - Dominion (Discard)","Reckoning - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Benediction 8", "items": ["Benediction - Katana","Benediction - Purify (Fire)","Benediction - Purify (Discard)","Benediction - Elevate (Fire)","Benediction - Elevate (Discard)","Benediction - Godspeed (Fire)","Benediction - Godspeed (Discard)","Benediction - Stomp (Fire)","Benediction - Stomp (Discard)","Benediction - Fireball (Fire)","Benediction - Fireball (Discard)","Benediction - Dominion (Fire)","Benediction - Dominion (Discard)","Benediction - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Apocrypha 9", "items": ["Apocrypha - Katana","Apocrypha - Purify (Fire)","Apocrypha - Purify (Discard)","Apocrypha - Elevate (Fire)","Apocrypha - Elevate (Discard)","Apocrypha - Godspeed (Fire)","Apocrypha - Godspeed (Discard)","Apocrypha - Stomp (Fire)","Apocrypha - Stomp (Discard)","Apocrypha - Fireball (Fire)","Apocrypha - Fireball (Discard)","Apocrypha - Dominion (Fire)","Apocrypha - Dominion (Discard)","Apocrypha - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "The Third Temple 10", "items": ["The Third Temple - Katana","The Third Temple - Purify (Fire)","The Third Temple - Purify (Discard)","The Third Temple - Elevate (Fire)","The Third Temple - Elevate (Discard)","The Third Temple - Godspeed (Fire)","The Third Temple - Godspeed (Discard)","The Third Temple - Stomp (Fire)","The Third Temple - Stomp (Discard)","The Third Temple - Fireball (Fire)","The Third Temple - Fireball (Discard)","The Third Temple - Dominion (Fire)","The Third Temple - Dominion (Discard)","The Third Temple - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Thousand Pound Butterfly 11", "items": ["Thousand Pound Butterfly - Katana","Thousand Pound Butterfly - Purify (Fire)","Thousand Pound Butterfly - Purify (Discard)","Thousand Pound Butterfly - Elevate (Fire)","Thousand Pound Butterfly - Elevate (Discard)","Thousand Pound Butterfly - Godspeed (Fire)","Thousand Pound Butterfly - Godspeed (Discard)","Thousand Pound Butterfly - Stomp (Fire)","Thousand Pound Butterfly - Stomp (Discard)","Thousand Pound Butterfly - Fireball (Fire)","Thousand Pound Butterfly - Fireball (Discard)","Thousand Pound Butterfly - Dominion (Fire)","Thousand Pound Butterfly - Dominion (Discard)","Thousand Pound Butterfly - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Hand of God 12", "items": ["Hand of God - Katana","Hand of God - Purify (Fire)","Hand of God - Purify (Discard)","Hand of God - Elevate (Fire)","Hand of God - Elevate (Discard)","Hand of God - Godspeed (Fire)","Hand of God - Godspeed (Discard)","Hand of God - Stomp (Fire)","Hand of God - Stomp (Discard)","Hand of God - Fireball (Fire)","Hand of God - Fireball (Discard)","Hand of God - Dominion (Fire)","Hand of God - Dominion (Discard)","Hand of God - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Red Sidequests R", "items": ["Red Sidequests - Katana","Red Sidequests - Purify (Fire)","Red Sidequests - Purify (Discard)","Red Sidequests - Elevate (Fire)","Red Sidequests - Elevate (Discard)","Red Sidequests - Godspeed (Fire)","Red Sidequests - Godspeed (Discard)","Red Sidequests - Stomp (Fire)","Red Sidequests - Stomp (Discard)","Red Sidequests - Fireball (Fire)","Red Sidequests - Fireball (Discard)","Red Sidequests - Dominion (Fire)","Red Sidequests - Dominion (Discard)","Red Sidequests - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Violet Sidequests V", "items": ["Violet Sidequests - Katana","Violet Sidequests - Purify (Fire)","Violet Sidequests - Purify (Discard)","Violet Sidequests - Elevate (Fire)","Violet Sidequests - Elevate (Discard)","Violet Sidequests - Godspeed (Fire)","Violet Sidequests - Godspeed (Discard)","Violet Sidequests - Stomp (Fire)","Violet Sidequests - Stomp (Discard)","Violet Sidequests - Fireball (Fire)","Violet Sidequests - Fireball (Discard)","Violet Sidequests - Dominion (Fire)","Violet Sidequests - Dominion (Discard)","Violet Sidequests - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Yellow Sidequests Y", "items": ["Yellow Sidequests - Katana","Yellow Sidequests - Purify (Fire)","Yellow Sidequests - Purify (Discard)","Yellow Sidequests - Elevate (Fire)","Yellow Sidequests - Elevate (Discard)","Yellow Sidequests - Godspeed (Fire)","Yellow Sidequests - Godspeed (Discard)","Yellow Sidequests - Stomp (Fire)","Yellow Sidequests - Stomp (Discard)","Yellow Sidequests - Fireball (Fire)","Yellow Sidequests - Fireball (Discard)","Yellow Sidequests - Dominion (Fire)","Yellow Sidequests - Dominion (Discard)","Yellow Sidequests - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 1", "items": ["Mission 1 - Katana","Mission 1 - Purify (Fire)","Mission 1 - Purify (Discard)","Mission 1 - Elevate (Fire)","Mission 1 - Elevate (Discard)","Mission 1 - Godspeed (Fire)","Mission 1 - Godspeed (Discard)","Mission 1 - Stomp (Fire)","Mission 1 - Stomp (Discard)","Mission 1 - Fireball (Fire)","Mission 1 - Fireball (Discard)","Mission 1 - Dominion (Fire)","Mission 1 - Dominion (Discard)","Mission 1 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 2", "items": ["Mission 2 - Katana","Mission 2 - Purify (Fire)","Mission 2 - Purify (Discard)","Mission 2 - Elevate (Fire)","Mission 2 - Elevate (Discard)","Mission 2 - Godspeed (Fire)","Mission 2 - Godspeed (Discard)","Mission 2 - Stomp (Fire)","Mission 2 - Stomp (Discard)","Mission 2 - Fireball (Fire)","Mission 2 - Fireball (Discard)","Mission 2 - Dominion (Fire)","Mission 2 - Dominion (Discard)","Mission 2 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 3", "items": ["Mission 3 - Katana","Mission 3 - Purify (Fire)","Mission 3 - Purify (Discard)","Mission 3 - Elevate (Fire)","Mission 3 - Elevate (Discard)","Mission 3 - Godspeed (Fire)","Mission 3 - Godspeed (Discard)","Mission 3 - Stomp (Fire)","Mission 3 - Stomp (Discard)","Mission 3 - Fireball (Fire)","Mission 3 - Fireball (Discard)","Mission 3 - Dominion (Fire)","Mission 3 - Dominion (Discard)","Mission 3 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 4", "items": ["Mission 4 - Katana","Mission 4 - Purify (Fire)","Mission 4 - Purify (Discard)","Mission 4 - Elevate (Fire)","Mission 4 - Elevate (Discard)","Mission 4 - Godspeed (Fire)","Mission 4 - Godspeed (Discard)","Mission 4 - Stomp (Fire)","Mission 4 - Stomp (Discard)","Mission 4 - Fireball (Fire)","Mission 4 - Fireball (Discard)","Mission 4 - Dominion (Fire)","Mission 4 - Dominion (Discard)","Mission 4 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 5", "items": ["Mission 5 - Katana","Mission 5 - Purify (Fire)","Mission 5 - Purify (Discard)","Mission 5 - Elevate (Fire)","Mission 5 - Elevate (Discard)","Mission 5 - Godspeed (Fire)","Mission 5 - Godspeed (Discard)","Mission 5 - Stomp (Fire)","Mission 5 - Stomp (Discard)","Mission 5 - Fireball (Fire)","Mission 5 - Fireball (Discard)","Mission 5 - Dominion (Fire)","Mission 5 - Dominion (Discard)","Mission 5 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 6", "items": ["Mission 6 - Katana","Mission 6 - Purify (Fire)","Mission 6 - Purify (Discard)","Mission 6 - Elevate (Fire)","Mission 6 - Elevate (Discard)","Mission 6 - Godspeed (Fire)","Mission 6 - Godspeed (Discard)","Mission 6 - Stomp (Fire)","Mission 6 - Stomp (Discard)","Mission 6 - Fireball (Fire)","Mission 6 - Fireball (Discard)","Mission 6 - Dominion (Fire)","Mission 6 - Dominion (Discard)","Mission 6 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 7", "items": ["Mission 7 - Katana","Mission 7 - Purify (Fire)","Mission 7 - Purify (Discard)","Mission 7 - Elevate (Fire)","Mission 7 - Elevate (Discard)","Mission 7 - Godspeed (Fire)","Mission 7 - Godspeed (Discard)","Mission 7 - Stomp (Fire)","Mission 7 - Stomp (Discard)","Mission 7 - Fireball (Fire)","Mission 7 - Fireball (Discard)","Mission 7 - Dominion (Fire)","Mission 7 - Dominion (Discard)","Mission 7 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 8", "items": ["Mission 8 - Katana","Mission 8 - Purify (Fire)","Mission 8 - Purify (Discard)","Mission 8 - Elevate (Fire)","Mission 8 - Elevate (Discard)","Mission 8 - Godspeed (Fire)","Mission 8 - Godspeed (Discard)","Mission 8 - Stomp (Fire)","Mission 8 - Stomp (Discard)","Mission 8 - Fireball (Fire)","Mission 8 - Fireball (Discard)","Mission 8 - Dominion (Fire)","Mission 8 - Dominion (Discard)","Mission 8 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 9", "items": ["Mission 9 - Katana","Mission 9 - Purify (Fire)","Mission 9 - Purify (Discard)","Mission 9 - Elevate (Fire)","Mission 9 - Elevate (Discard)","Mission 9 - Godspeed (Fire)","Mission 9 - Godspeed (Discard)","Mission 9 - Stomp (Fire)","Mission 9 - Stomp (Discard)","Mission 9 - Fireball (Fire)","Mission 9 - Fireball (Discard)","Mission 9 - Dominion (Fire)","Mission 9 - Dominion (Discard)","Mission 9 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 10", "items": ["Mission 10 - Katana","Mission 10 - Purify (Fire)","Mission 10 - Purify (Discard)","Mission 10 - Elevate (Fire)","Mission 10 - Elevate (Discard)","Mission 10 - Godspeed (Fire)","Mission 10 - Godspeed (Discard)","Mission 10 - Stomp (Fire)","Mission 10 - Stomp (Discard)","Mission 10 - Fireball (Fire)","Mission 10 - Fireball (Discard)","Mission 10 - Dominion (Fire)","Mission 10 - Dominion (Discard)","Mission 10 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 11", "items": ["Mission 11 - Katana","Mission 11 - Purify (Fire)","Mission 11 - Purify (Discard)","Mission 11 - Elevate (Fire)","Mission 11 - Elevate (Discard)","Mission 11 - Godspeed (Fire)","Mission 11 - Godspeed (Discard)","Mission 11 - Stomp (Fire)","Mission 11 - Stomp (Discard)","Mission 11 - Fireball (Fire)","Mission 11 - Fireball (Discard)","Mission 11 - Dominion (Fire)","Mission 11 - Dominion (Discard)","Mission 11 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 12", "items": ["Mission 12 - Katana","Mission 12 - Purify (Fire)","Mission 12 - Purify (Discard)","Mission 12 - Elevate (Fire)","Mission 12 - Elevate (Discard)","Mission 12 - Godspeed (Fire)","Mission 12 - Godspeed (Discard)","Mission 12 - Stomp (Fire)","Mission 12 - Stomp (Discard)","Mission 12 - Fireball (Fire)","Mission 12 - Fireball (Discard)","Mission 12 - Dominion (Fire)","Mission 12 - Dominion (Discard)","Mission 12 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 13", "items": ["Mission 13 - Katana","Mission 13 - Purify (Fire)","Mission 13 - Purify (Discard)","Mission 13 - Elevate (Fire)","Mission 13 - Elevate (Discard)","Mission 13 - Godspeed (Fire)","Mission 13 - Godspeed (Discard)","Mission 13 - Stomp (Fire)","Mission 13 - Stomp (Discard)","Mission 13 - Fireball (Fire)","Mission 13 - Fireball (Discard)","Mission 13 - Dominion (Fire)","Mission 13 - Dominion (Discard)","Mission 13 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 14", "items": ["Mission 14 - Katana","Mission 14 - Purify (Fire)","Mission 14 - Purify (Discard)","Mission 14 - Elevate (Fire)","Mission 14 - Elevate (Discard)","Mission 14 - Godspeed (Fire)","Mission 14 - Godspeed (Discard)","Mission 14 - Stomp (Fire)","Mission 14 - Stomp (Discard)","Mission 14 - Fireball (Fire)","Mission 14 - Fireball (Discard)","Mission 14 - Dominion (Fire)","Mission 14 - Dominion (Discard)","Mission 14 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 15", "items": ["Mission 15 - Katana","Mission 15 - Purify (Fire)","Mission 15 - Purify (Discard)","Mission 15 - Elevate (Fire)","Mission 15 - Elevate (Discard)","Mission 15 - Godspeed (Fire)","Mission 15 - Godspeed (Discard)","Mission 15 - Stomp (Fire)","Mission 15 - Stomp (Discard)","Mission 15 - Fireball (Fire)","Mission 15 - Fireball (Discard)","Mission 15 - Dominion (Fire)","Mission 15 - Dominion (Discard)","Mission 15 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 16", "items": ["Mission 16 - Katana","Mission 16 - Purify (Fire)","Mission 16 - Purify (Discard)","Mission 16 - Elevate (Fire)","Mission 16 - Elevate (Discard)","Mission 16 - Godspeed (Fire)","Mission 16 - Godspeed (Discard)","Mission 16 - Stomp (Fire)","Mission 16 - Stomp (Discard)","Mission 16 - Fireball (Fire)","Mission 16 - Fireball (Discard)","Mission 16 - Dominion (Fire)","Mission 16 - Dominion (Discard)","Mission 16 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 17", "items": ["Mission 17 - Katana","Mission 17 - Purify (Fire)","Mission 17 - Purify (Discard)","Mission 17 - Elevate (Fire)","Mission 17 - Elevate (Discard)","Mission 17 - Godspeed (Fire)","Mission 17 - Godspeed (Discard)","Mission 17 - Stomp (Fire)","Mission 17 - Stomp (Discard)","Mission 17 - Fireball (Fire)","Mission 17 - Fireball (Discard)","Mission 17 - Dominion (Fire)","Mission 17 - Dominion (Discard)","Mission 17 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 18", "items": ["Mission 18 - Katana","Mission 18 - Purify (Fire)","Mission 18 - Purify (Discard)","Mission 18 - Elevate (Fire)","Mission 18 - Elevate (Discard)","Mission 18 - Godspeed (Fire)","Mission 18 - Godspeed (Discard)","Mission 18 - Stomp (Fire)","Mission 18 - Stomp (Discard)","Mission 18 - Fireball (Fire)","Mission 18 - Fireball (Discard)","Mission 18 - Dominion (Fire)","Mission 18 - Dominion (Discard)","Mission 18 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 19", "items": ["Mission 19 - Katana","Mission 19 - Purify (Fire)","Mission 19 - Purify (Discard)","Mission 19 - Elevate (Fire)","Mission 19 - Elevate (Discard)","Mission 19 - Godspeed (Fire)","Mission 19 - Godspeed (Discard)","Mission 19 - Stomp (Fire)","Mission 19 - Stomp (Discard)","Mission 19 - Fireball (Fire)","Mission 19 - Fireball (Discard)","Mission 19 - Dominion (Fire)","Mission 19 - Dominion (Discard)","Mission 19 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 20", "items": ["Mission 20 - Katana","Mission 20 - Purify (Fire)","Mission 20 - Purify (Discard)","Mission 20 - Elevate (Fire)","Mission 20 - Elevate (Discard)","Mission 20 - Godspeed (Fire)","Mission 20 - Godspeed (Discard)","Mission 20 - Stomp (Fire)","Mission 20 - Stomp (Discard)","Mission 20 - Fireball (Fire)","Mission 20 - Fireball (Discard)","Mission 20 - Dominion (Fire)","Mission 20 - Dominion (Discard)","Mission 20 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 21", "items": ["Mission 21 - Katana","Mission 21 - Purify (Fire)","Mission 21 - Purify (Discard)","Mission 21 - Elevate (Fire)","Mission 21 - Elevate (Discard)","Mission 21 - Godspeed (Fire)","Mission 21 - Godspeed (Discard)","Mission 21 - Stomp (Fire)","Mission 21 - Stomp (Discard)","Mission 21 - Fireball (Fire)","Mission 21 - Fireball (Discard)","Mission 21 - Dominion (Fire)","Mission 21 - Dominion (Discard)","Mission 21 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 22", "items": ["Mission 22 - Katana","Mission 22 - Purify (Fire)","Mission 22 - Purify (Discard)","Mission 22 - Elevate (Fire)","Mission 22 - Elevate (Discard)","Mission 22 - Godspeed (Fire)","Mission 22 - Godspeed (Discard)","Mission 22 - Stomp (Fire)","Mission 22 - Stomp (Discard)","Mission 22 - Fireball (Fire)","Mission 22 - Fireball (Discard)","Mission 22 - Dominion (Fire)","Mission 22 - Dominion (Discard)","Mission 22 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 23", "items": ["Mission 23 - Katana","Mission 23 - Purify (Fire)","Mission 23 - Purify (Discard)","Mission 23 - Elevate (Fire)","Mission 23 - Elevate (Discard)","Mission 23 - Godspeed (Fire)","Mission 23 - Godspeed (Discard)","Mission 23 - Stomp (Fire)","Mission 23 - Stomp (Discard)","Mission 23 - Fireball (Fire)","Mission 23 - Fireball (Discard)","Mission 23 - Dominion (Fire)","Mission 23 - Dominion (Discard)","Mission 23 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 24", "items": ["Mission 24 - Katana","Mission 24 - Purify (Fire)","Mission 24 - Purify (Discard)","Mission 24 - Elevate (Fire)","Mission 24 - Elevate (Discard)","Mission 24 - Godspeed (Fire)","Mission 24 - Godspeed (Discard)","Mission 24 - Stomp (Fire)","Mission 24 - Stomp (Discard)","Mission 24 - Fireball (Fire)","Mission 24 - Fireball (Discard)","Mission 24 - Dominion (Fire)","Mission 24 - Dominion (Discard)","Mission 24 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 25", "items": ["Mission 25 - Katana","Mission 25 - Purify (Fire)","Mission 25 - Purify (Discard)","Mission 25 - Elevate (Fire)","Mission 25 - Elevate (Discard)","Mission 25 - Godspeed (Fire)","Mission 25 - Godspeed (Discard)","Mission 25 - Stomp (Fire)","Mission 25 - Stomp (Discard)","Mission 25 - Fireball (Fire)","Mission 25 - Fireball (Discard)","Mission 25 - Dominion (Fire)","Mission 25 - Dominion (Discard)","Mission 25 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 26", "items": ["Mission 26 - Katana","Mission 26 - Purify (Fire)","Mission 26 - Purify (Discard)","Mission 26 - Elevate (Fire)","Mission 26 - Elevate (Discard)","Mission 26 - Godspeed (Fire)","Mission 26 - Godspeed (Discard)","Mission 26 - Stomp (Fire)","Mission 26 - Stomp (Discard)","Mission 26 - Fireball (Fire)","Mission 26 - Fireball (Discard)","Mission 26 - Dominion (Fire)","Mission 26 - Dominion (Discard)","Mission 26 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 27", "items": ["Mission 27 - Katana","Mission 27 - Purify (Fire)","Mission 27 - Purify (Discard)","Mission 27 - Elevate (Fire)","Mission 27 - Elevate (Discard)","Mission 27 - Godspeed (Fire)","Mission 27 - Godspeed (Discard)","Mission 27 - Stomp (Fire)","Mission 27 - Stomp (Discard)","Mission 27 - Fireball (Fire)","Mission 27 - Fireball (Discard)","Mission 27 - Dominion (Fire)","Mission 27 - Dominion (Discard)","Mission 27 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 28", "items": ["Mission 28 - Katana","Mission 28 - Purify (Fire)","Mission 28 - Purify (Discard)","Mission 28 - Elevate (Fire)","Mission 28 - Elevate (Discard)","Mission 28 - Godspeed (Fire)","Mission 28 - Godspeed (Discard)","Mission 28 - Stomp (Fire)","Mission 28 - Stomp (Discard)","Mission 28 - Fireball (Fire)","Mission 28 - Fireball (Discard)","Mission 28 - Dominion (Fire)","Mission 28 - Dominion (Discard)","Mission 28 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 29", "items": ["Mission 29 - Katana","Mission 29 - Purify (Fire)","Mission 29 - Purify (Discard)","Mission 29 - Elevate (Fire)","Mission 29 - Elevate (Discard)","Mission 29 - Godspeed (Fire)","Mission 29 - Godspeed (Discard)","Mission 29 - Stomp (Fire)","Mission 29 - Stomp (Discard)","Mission 29 - Fireball (Fire)","Mission 29 - Fireball (Discard)","Mission 29 - Dominion (Fire)","Mission 29 - Dominion (Discard)","Mission 29 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 30", "items": ["Mission 30 - Katana","Mission 30 - Purify (Fire)","Mission 30 - Purify (Discard)","Mission 30 - Elevate (Fire)","Mission 30 - Elevate (Discard)","Mission 30 - Godspeed (Fire)","Mission 30 - Godspeed (Discard)","Mission 30 - Stomp (Fire)","Mission 30 - Stomp (Discard)","Mission 30 - Fireball (Fire)","Mission 30 - Fireball (Discard)","Mission 30 - Dominion (Fire)","Mission 30 - Dominion (Discard)","Mission 30 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 31", "items": ["Mission 31 - Katana","Mission 31 - Purify (Fire)","Mission 31 - Purify (Discard)","Mission 31 - Elevate (Fire)","Mission 31 - Elevate (Discard)","Mission 31 - Godspeed (Fire)","Mission 31 - Godspeed (Discard)","Mission 31 - Stomp (Fire)","Mission 31 - Stomp (Discard)","Mission 31 - Fireball (Fire)","Mission 31 - Fireball (Discard)","Mission 31 - Dominion (Fire)","Mission 31 - Dominion (Discard)","Mission 31 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 32", "items": ["Mission 32 - Katana","Mission 32 - Purify (Fire)","Mission 32 - Purify (Discard)","Mission 32 - Elevate (Fire)","Mission 32 - Elevate (Discard)","Mission 32 - Godspeed (Fire)","Mission 32 - Godspeed (Discard)","Mission 32 - Stomp (Fire)","Mission 32 - Stomp (Discard)","Mission 32 - Fireball (Fire)","Mission 32 - Fireball (Discard)","Mission 32 - Dominion (Fire)","Mission 32 - Dominion (Discard)","Mission 32 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 33", "items": ["Mission 33 - Katana","Mission 33 - Purify (Fire)","Mission 33 - Purify (Discard)","Mission 33 - Elevate (Fire)","Mission 33 - Elevate (Discard)","Mission 33 - Godspeed (Fire)","Mission 33 - Godspeed (Discard)","Mission 33 - Stomp (Fire)","Mission 33 - Stomp (Discard)","Mission 33 - Fireball (Fire)","Mission 33 - Fireball (Discard)","Mission 33 - Dominion (Fire)","Mission 33 - Dominion (Discard)","Mission 33 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 34", "items": ["Mission 34 - Katana","Mission 34 - Purify (Fire)","Mission 34 - Purify (Discard)","Mission 34 - Elevate (Fire)","Mission 34 - Elevate (Discard)","Mission 34 - Godspeed (Fire)","Mission 34 - Godspeed (Discard)","Mission 34 - Stomp (Fire)","Mission 34 - Stomp (Discard)","Mission 34 - Fireball (Fire)","Mission 34 - Fireball (Discard)","Mission 34 - Dominion (Fire)","Mission 34 - Dominion (Discard)","Mission 34 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 35", "items": ["Mission 35 - Katana","Mission 35 - Purify (Fire)","Mission 35 - Purify (Discard)","Mission 35 - Elevate (Fire)","Mission 35 - Elevate (Discard)","Mission 35 - Godspeed (Fire)","Mission 35 - Godspeed (Discard)","Mission 35 - Stomp (Fire)","Mission 35 - Stomp (Discard)","Mission 35 - Fireball (Fire)","Mission 35 - Fireball (Discard)","Mission 35 - Dominion (Fire)","Mission 35 - Dominion (Discard)","Mission 35 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 36", "items": ["Mission 36 - Katana","Mission 36 - Purify (Fire)","Mission 36 - Purify (Discard)","Mission 36 - Elevate (Fire)","Mission 36 - Elevate (Discard)","Mission 36 - Godspeed (Fire)","Mission 36 - Godspeed (Discard)","Mission 36 - Stomp (Fire)","Mission 36 - Stomp (Discard)","Mission 36 - Fireball (Fire)","Mission 36 - Fireball (Discard)","Mission 36 - Dominion (Fire)","Mission 36 - Dominion (Discard)","Mission 36 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 37", "items": ["Mission 37 - Katana","Mission 37 - Purify (Fire)","Mission 37 - Purify (Discard)","Mission 37 - Elevate (Fire)","Mission 37 - Elevate (Discard)","Mission 37 - Godspeed (Fire)","Mission 37 - Godspeed (Discard)","Mission 37 - Stomp (Fire)","Mission 37 - Stomp (Discard)","Mission 37 - Fireball (Fire)","Mission 37 - Fireball (Discard)","Mission 37 - Dominion (Fire)","Mission 37 - Dominion (Discard)","Mission 37 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 38", "items": ["Mission 38 - Katana","Mission 38 - Purify (Fire)","Mission 38 - Purify (Discard)","Mission 38 - Elevate (Fire)","Mission 38 - Elevate (Discard)","Mission 38 - Godspeed (Fire)","Mission 38 - Godspeed (Discard)","Mission 38 - Stomp (Fire)","Mission 38 - Stomp (Discard)","Mission 38 - Fireball (Fire)","Mission 38 - Fireball (Discard)","Mission 38 - Dominion (Fire)","Mission 38 - Dominion (Discard)","Mission 38 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 39", "items": ["Mission 39 - Katana","Mission 39 - Purify (Fire)","Mission 39 - Purify (Discard)","Mission 39 - Elevate (Fire)","Mission 39 - Elevate (Discard)","Mission 39 - Godspeed (Fire)","Mission 39 - Godspeed (Discard)","Mission 39 - Stomp (Fire)","Mission 39 - Stomp (Discard)","Mission 39 - Fireball (Fire)","Mission 39 - Fireball (Discard)","Mission 39 - Dominion (Fire)","Mission 39 - Dominion (Discard)","Mission 39 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 40", "items": ["Mission 40 - Katana","Mission 40 - Purify (Fire)","Mission 40 - Purify (Discard)","Mission 40 - Elevate (Fire)","Mission 40 - Elevate (Discard)","Mission 40 - Godspeed (Fire)","Mission 40 - Godspeed (Discard)","Mission 40 - Stomp (Fire)","Mission 40 - Stomp (Discard)","Mission 40 - Fireball (Fire)","Mission 40 - Fireball (Discard)","Mission 40 - Dominion (Fire)","Mission 40 - Dominion (Discard)","Mission 40 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 41", "items": ["Mission 41 - Katana","Mission 41 - Purify (Fire)","Mission 41 - Purify (Discard)","Mission 41 - Elevate (Fire)","Mission 41 - Elevate (Discard)","Mission 41 - Godspeed (Fire)","Mission 41 - Godspeed (Discard)","Mission 41 - Stomp (Fire)","Mission 41 - Stomp (Discard)","Mission 41 - Fireball (Fire)","Mission 41 - Fireball (Discard)","Mission 41 - Dominion (Fire)","Mission 41 - Dominion (Discard)","Mission 41 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 42", "items": ["Mission 42 - Katana","Mission 42 - Purify (Fire)","Mission 42 - Purify (Discard)","Mission 42 - Elevate (Fire)","Mission 42 - Elevate (Discard)","Mission 42 - Godspeed (Fire)","Mission 42 - Godspeed (Discard)","Mission 42 - Stomp (Fire)","Mission 42 - Stomp (Discard)","Mission 42 - Fireball (Fire)","Mission 42 - Fireball (Discard)","Mission 42 - Dominion (Fire)","Mission 42 - Dominion (Discard)","Mission 42 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 43", "items": ["Mission 43 - Katana","Mission 43 - Purify (Fire)","Mission 43 - Purify (Discard)","Mission 43 - Elevate (Fire)","Mission 43 - Elevate (Discard)","Mission 43 - Godspeed (Fire)","Mission 43 - Godspeed (Discard)","Mission 43 - Stomp (Fire)","Mission 43 - Stomp (Discard)","Mission 43 - Fireball (Fire)","Mission 43 - Fireball (Discard)","Mission 43 - Dominion (Fire)","Mission 43 - Dominion (Discard)","Mission 43 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 44", "items": ["Mission 44 - Katana","Mission 44 - Purify (Fire)","Mission 44 - Purify (Discard)","Mission 44 - Elevate (Fire)","Mission 44 - Elevate (Discard)","Mission 44 - Godspeed (Fire)","Mission 44 - Godspeed (Discard)","Mission 44 - Stomp (Fire)","Mission 44 - Stomp (Discard)","Mission 44 - Fireball (Fire)","Mission 44 - Fireball (Discard)","Mission 44 - Dominion (Fire)","Mission 44 - Dominion (Discard)","Mission 44 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 45", "items": ["Mission 45 - Katana","Mission 45 - Purify (Fire)","Mission 45 - Purify (Discard)","Mission 45 - Elevate (Fire)","Mission 45 - Elevate (Discard)","Mission 45 - Godspeed (Fire)","Mission 45 - Godspeed (Discard)","Mission 45 - Stomp (Fire)","Mission 45 - Stomp (Discard)","Mission 45 - Fireball (Fire)","Mission 45 - Fireball (Discard)","Mission 45 - Dominion (Fire)","Mission 45 - Dominion (Discard)","Mission 45 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 46", "items": ["Mission 46 - Katana","Mission 46 - Purify (Fire)","Mission 46 - Purify (Discard)","Mission 46 - Elevate (Fire)","Mission 46 - Elevate (Discard)","Mission 46 - Godspeed (Fire)","Mission 46 - Godspeed (Discard)","Mission 46 - Stomp (Fire)","Mission 46 - Stomp (Discard)","Mission 46 - Fireball (Fire)","Mission 46 - Fireball (Discard)","Mission 46 - Dominion (Fire)","Mission 46 - Dominion (Discard)","Mission 46 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 47", "items": ["Mission 47 - Katana","Mission 47 - Purify (Fire)","Mission 47 - Purify (Discard)","Mission 47 - Elevate (Fire)","Mission 47 - Elevate (Discard)","Mission 47 - Godspeed (Fire)","Mission 47 - Godspeed (Discard)","Mission 47 - Stomp (Fire)","Mission 47 - Stomp (Discard)","Mission 47 - Fireball (Fire)","Mission 47 - Fireball (Discard)","Mission 47 - Dominion (Fire)","Mission 47 - Dominion (Discard)","Mission 47 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 48", "items": ["Mission 48 - Katana","Mission 48 - Purify (Fire)","Mission 48 - Purify (Discard)","Mission 48 - Elevate (Fire)","Mission 48 - Elevate (Discard)","Mission 48 - Godspeed (Fire)","Mission 48 - Godspeed (Discard)","Mission 48 - Stomp (Fire)","Mission 48 - Stomp (Discard)","Mission 48 - Fireball (Fire)","Mission 48 - Fireball (Discard)","Mission 48 - Dominion (Fire)","Mission 48 - Dominion (Discard)","Mission 48 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 49", "items": ["Mission 49 - Katana","Mission 49 - Purify (Fire)","Mission 49 - Purify (Discard)","Mission 49 - Elevate (Fire)","Mission 49 - Elevate (Discard)","Mission 49 - Godspeed (Fire)","Mission 49 - Godspeed (Discard)","Mission 49 - Stomp (Fire)","Mission 49 - Stomp (Discard)","Mission 49 - Fireball (Fire)","Mission 49 - Fireball (Discard)","Mission 49 - Dominion (Fire)","Mission 49 - Dominion (Discard)","Mission 49 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 50", "items": ["Mission 50 - Katana","Mission 50 - Purify (Fire)","Mission 50 - Purify (Discard)","Mission 50 - Elevate (Fire)","Mission 50 - Elevate (Discard)","Mission 50 - Godspeed (Fire)","Mission 50 - Godspeed (Discard)","Mission 50 - Stomp (Fire)","Mission 50 - Stomp (Discard)","Mission 50 - Fireball (Fire)","Mission 50 - Fireball (Discard)","Mission 50 - Dominion (Fire)","Mission 50 - Dominion (Discard)","Mission 50 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 51", "items": ["Mission 51 - Katana","Mission 51 - Purify (Fire)","Mission 51 - Purify (Discard)","Mission 51 - Elevate (Fire)","Mission 51 - Elevate (Discard)","Mission 51 - Godspeed (Fire)","Mission 51 - Godspeed (Discard)","Mission 51 - Stomp (Fire)","Mission 51 - Stomp (Discard)","Mission 51 - Fireball (Fire)","Mission 51 - Fireball (Discard)","Mission 51 - Dominion (Fire)","Mission 51 - Dominion (Discard)","Mission 51 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 52", "items": ["Mission 52 - Katana","Mission 52 - Purify (Fire)","Mission 52 - Purify (Discard)","Mission 52 - Elevate (Fire)","Mission 52 - Elevate (Discard)","Mission 52 - Godspeed (Fire)","Mission 52 - Godspeed (Discard)","Mission 52 - Stomp (Fire)","Mission 52 - Stomp (Discard)","Mission 52 - Fireball (Fire)","Mission 52 - Fireball (Discard)","Mission 52 - Dominion (Fire)","Mission 52 - Dominion (Discard)","Mission 52 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 53", "items": ["Mission 53 - Katana","Mission 53 - Purify (Fire)","Mission 53 - Purify (Discard)","Mission 53 - Elevate (Fire)","Mission 53 - Elevate (Discard)","Mission 53 - Godspeed (Fire)","Mission 53 - Godspeed (Discard)","Mission 53 - Stomp (Fire)","Mission 53 - Stomp (Discard)","Mission 53 - Fireball (Fire)","Mission 53 - Fireball (Discard)","Mission 53 - Dominion (Fire)","Mission 53 - Dominion (Discard)","Mission 53 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 54", "items": ["Mission 54 - Katana","Mission 54 - Purify (Fire)","Mission 54 - Purify (Discard)","Mission 54 - Elevate (Fire)","Mission 54 - Elevate (Discard)","Mission 54 - Godspeed (Fire)","Mission 54 - Godspeed (Discard)","Mission 54 - Stomp (Fire)","Mission 54 - Stomp (Discard)","Mission 54 - Fireball (Fire)","Mission 54 - Fireball (Discard)","Mission 54 - Dominion (Fire)","Mission 54 - Dominion (Discard)","Mission 54 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 55", "items": ["Mission 55 - Katana","Mission 55 - Purify (Fire)","Mission 55 - Purify (Discard)","Mission 55 - Elevate (Fire)","Mission 55 - Elevate (Discard)","Mission 55 - Godspeed (Fire)","Mission 55 - Godspeed (Discard)","Mission 55 - Stomp (Fire)","Mission 55 - Stomp (Discard)","Mission 55 - Fireball (Fire)","Mission 55 - Fireball (Discard)","Mission 55 - Dominion (Fire)","Mission 55 - Dominion (Discard)","Mission 55 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 56", "items": ["Mission 56 - Katana","Mission 56 - Purify (Fire)","Mission 56 - Purify (Discard)","Mission 56 - Elevate (Fire)","Mission 56 - Elevate (Discard)","Mission 56 - Godspeed (Fire)","Mission 56 - Godspeed (Discard)","Mission 56 - Stomp (Fire)","Mission 56 - Stomp (Discard)","Mission 56 - Fireball (Fire)","Mission 56 - Fireball (Discard)","Mission 56 - Dominion (Fire)","Mission 56 - Dominion (Discard)","Mission 56 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 57", "items": ["Mission 57 - Katana","Mission 57 - Purify (Fire)","Mission 57 - Purify (Discard)","Mission 57 - Elevate (Fire)","Mission 57 - Elevate (Discard)","Mission 57 - Godspeed (Fire)","Mission 57 - Godspeed (Discard)","Mission 57 - Stomp (Fire)","Mission 57 - Stomp (Discard)","Mission 57 - Fireball (Fire)","Mission 57 - Fireball (Discard)","Mission 57 - Dominion (Fire)","Mission 57 - Dominion (Discard)","Mission 57 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 58", "items": ["Mission 58 - Katana","Mission 58 - Purify (Fire)","Mission 58 - Purify (Discard)","Mission 58 - Elevate (Fire)","Mission 58 - Elevate (Discard)","Mission 58 - Godspeed (Fire)","Mission 58 - Godspeed (Discard)","Mission 58 - Stomp (Fire)","Mission 58 - Stomp (Discard)","Mission 58 - Fireball (Fire)","Mission 58 - Fireball (Discard)","Mission 58 - Dominion (Fire)","Mission 58 - Dominion (Discard)","Mission 58 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 59", "items": ["Mission 59 - Katana","Mission 59 - Purify (Fire)","Mission 59 - Purify (Discard)","Mission 59 - Elevate (Fire)","Mission 59 - Elevate (Discard)","Mission 59 - Godspeed (Fire)","Mission 59 - Godspeed (Discard)","Mission 59 - Stomp (Fire)","Mission 59 - Stomp (Discard)","Mission 59 - Fireball (Fire)","Mission 59 - Fireball (Discard)","Mission 59 - Dominion (Fire)","Mission 59 - Dominion (Discard)","Mission 59 - Book of Life"],"orientation": "lr", "cols": 14},
                                   { "name": "Mission 60", "items": ["Mission 60 - Katana","Mission 60 - Purify (Fire)","Mission 60 - Purify (Discard)","Mission 60 - Elevate (Fire)","Mission 60 - Elevate (Discard)","Mission 60 - Godspeed (Fire)","Mission 60 - Godspeed (Discard)","Mission 60 - Stomp (Fire)","Mission 60 - Stomp (Discard)","Mission 60 - Fireball (Fire)","Mission 60 - Fireball (Discard)","Mission 60 - Dominion (Fire)","Mission 60 - Dominion (Discard)","Mission 60 - Book of Life"],"orientation": "lr", "cols": 14}
                                  ]
       # the weight of my sins (and this dict) is immeasureable                            
    }
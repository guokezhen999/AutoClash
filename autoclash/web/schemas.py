from typing import Annotated, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from autoclash.vision.clan_games_catalog import default_clan_games_tasks, normalize_clan_games_tasks
from autoclash.vision.magic_item_catalog import normalize_buy_items, normalize_sell_items
from autoclash.workflows.search_config import combo_condition_issue, weighted_condition_issue


Count = Annotated[int, Field(ge=0, le=2**31 - 1)]
Positive = Annotated[Count, Field(gt=0)]
Percent = Annotated[int, Field(ge=1, le=100)]
NonNegFactor = Annotated[Union[int, float], Field(ge=0, le=2**31 - 1, allow_inf_nan=False)]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)


class WeightedCondition(StrictModel):
    enabled: bool = False
    dark_weight: Optional[NonNegFactor] = None
    threshold: Optional[Count] = None

    @model_validator(mode='after')
    def check_complete(self):
        issue = weighted_condition_issue(self.enabled, self.dark_weight, self.threshold)
        if issue:
            raise ValueError(issue)
        return self


class ComboCondition(StrictModel):
    enabled: bool = False
    gold_elixir_threshold: Optional[Count] = None
    dark_elixir_threshold: Optional[Count] = None

    @model_validator(mode='after')
    def check_complete(self):
        issue = combo_condition_issue(self.enabled, self.gold_elixir_threshold, self.dark_elixir_threshold)
        if issue:
            raise ValueError(issue)
        return self


class AdvancedSearch(StrictModel):
    enabled: bool = False
    weighted: WeightedCondition = Field(default_factory=WeightedCondition)
    combo: ComboCondition = Field(default_factory=ComboCondition)


class ClanGames(StrictModel):
    enabled: bool = False
    mode: Literal['accept', 'abandon_only'] = 'accept'
    max_score: Optional[Count] = None
    after_max_score: Literal['stop', 'abandon_only'] = 'stop'
    tasks: list[str] = Field(default_factory=lambda: list(default_clan_games_tasks()))

    @field_validator('tasks')
    @classmethod
    def check_tasks(cls, value):
        return list(normalize_clan_games_tasks(value, strict=True))


class Home(StrictModel):
    enabled: bool = False
    battles: Positive = 1
    max_skips: Count = 0
    gold: Optional[Count] = None
    elixir: Optional[Count] = None
    dark_elixir: Optional[Count] = None
    advanced_search: AdvancedSearch = Field(default_factory=AdvancedSearch)
    clan_games: ClanGames = Field(default_factory=ClanGames)
    wall_threshold: Optional[Percent] = None
    wall_spend_percent: Percent = 20
    event_rewards: bool = False
    donate_reinforcements: bool = False
    request_reinforcements: bool = True
    restart_after_deploy: bool = False


class Changes(StrictModel):
    selected: bool = False
    sell: bool = False
    buy: bool = False
    sell_items: list[str] = Field(default_factory=list)
    buy_items: list[str] = Field(default_factory=list)
    capital: bool = False
    skip_storage_ratio: Optional[Percent] = None
    capital_donate_threshold: Optional[Positive] = None
    home: Home = Field(default_factory=Home)

    @field_validator('sell_items')
    @classmethod
    def check_sell_items(cls, value):
        return list(normalize_sell_items(value))

    @field_validator('buy_items')
    @classmethod
    def check_buy_items(cls, value):
        return list(normalize_buy_items(value))

    @model_validator(mode='after')
    def check_fields(self):
        home_fields = set(self.home.model_fields_set)
        adv_set = 'advanced_search' in home_fields and bool(self.home.advanced_search.model_fields_set)
        cg_set = 'clan_games' in home_fields and bool(self.home.clan_games.model_fields_set)
        other_home_fields = home_fields - {'advanced_search', 'clan_games'}
        if not (self.model_fields_set - {'home'} or other_home_fields or adv_set or cg_set):
            raise ValueError('请选择要修改的字段')
        return self


class Patch(StrictModel):
    config_version: Count
    account_ids: list[Positive] = Field(min_length=1)
    changes: Changes


class ImportAccountConfig(StrictModel):
    config_version: Count
    source_serial: str = Field(min_length=1, max_length=128)
    mode: Literal['template', 'match_name'] = 'template'
    source_account_id: Optional[Positive] = None
    target_account_ids: list[Positive] = Field(min_length=1)
    include_selected: bool = False

    @model_validator(mode='after')
    def check_mode(self):
        if self.mode == 'template' and self.source_account_id is None:
            raise ValueError('请选择来源账号')
        if self.mode == 'match_name' and self.source_account_id is not None:
            raise ValueError('按同名账号导入无需指定来源账号')
        if len(self.target_account_ids) != len(set(self.target_account_ids)):
            raise ValueError('目标账号列表包含重复项')
        return self


class ShopClaim(StrictModel):
    account_ids: list[Positive] = Field(min_length=1)


class ShopToken(StrictModel):
    token: str = Field(min_length=1, max_length=1024)


class AccountEntry(StrictModel):
    id: Optional[Positive] = None
    name: str = Field(min_length=1, max_length=128)
    village: Optional[str] = Field(default=None, max_length=128)
    town_hall: Optional[Annotated[int, Field(ge=1, le=99)]] = None


class AccountsReplace(StrictModel):
    config_version: Count
    accounts: list[AccountEntry]


class AccountSelection(StrictModel):
    scan_id: str = Field(min_length=1)
    config_version: Count


class CwlMedalsStart(AccountSelection):
    account_ids: list[Positive] = Field(min_length=1)


class DonateAccount(StrictModel):
    account_id: Positive
    duration_minutes: Positive


class DonateStart(AccountSelection):
    accounts: list[DonateAccount] = Field(min_length=1)
    resource_threshold: Optional[Percent] = None
    loop_count: Optional[Positive] = None

    @model_validator(mode='after')
    def check_unique_accounts(self):
        ids = [item.account_id for item in self.accounts]
        if len(ids) != len(set(ids)):
            raise ValueError('账号列表包含重复项')
        return self


class Start(AccountSelection):
    loop_count: Optional[Positive] = 1


class Connect(StrictModel):
    address: str = Field(max_length=128)


class Migrate(StrictModel):
    source_serial: str = Field(min_length=1, max_length=128)
    target_serial: str = Field(min_length=1, max_length=128)


class Resolution(StrictModel):
    width: Optional[Positive] = None
    height: Optional[Positive] = None


class SaveScreenshots(StrictModel):
    save_screenshots: bool
    errors_only: bool = False

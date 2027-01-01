"""Subentry flow for electricity_prices: add or change a time-travel view of a home."""

from typing import TYPE_CHECKING, Any, NamedTuple

import probatio

from custom_components.electricity_prices.const import (
    CONF_HEADLESS,
    CONF_HOME_ID,
    CONF_REALISTIC_TOMORROW,
    CONF_TOMORROW_ARRIVAL_HOUR,
    CONF_VIRTUAL_TIME_OFFSET_DAYS,
    CONF_VIRTUAL_TIME_OFFSET_HOURS,
    CONF_VIRTUAL_TIME_OFFSET_MINUTES,
    CONF_VIRTUAL_TIME_OFFSET_MODE,
    CONF_VIRTUAL_TIME_OFFSET_YEARS,
    DEFAULT_HEADLESS,
    DEFAULT_REALISTIC_TOMORROW,
    DEFAULT_TOMORROW_ARRIVAL_HOUR,
)
from custom_components.electricity_prices.time_travel import (
    MODE_DAYS,
    MODE_YEARLY,
    QUARTER_HOURLY_SINCE,
    RETENTION_WARNING_DAYS,
    build_time_shift,
    max_selectable_days,
    max_selectable_years,
)
from custom_components.electricity_prices.utils.home_config import (
    ElectricityPricesHomeConfig,
    home_config_of_view,
    home_reference,
    iter_home_configs,
)
from custom_components.electricity_prices.utils.translations import (
    async_load_translations,
    get_custom_translation,
    get_translation,
)
from homeassistant.config_entries import ConfigSubentryFlow, SubentryFlowResult
from homeassistant.helpers.selector import (
    BooleanSelector,
    DurationSelector,
    DurationSelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)
from homeassistant.util import dt as dt_util

from .language import ElectricityPricesDialogLanguage
from .schemas import get_home_schema

if TYPE_CHECKING:
    from datetime import datetime

    from custom_components.electricity_prices.data import ElectricityPricesData

# Form key of the hours/minutes duration input (not persisted as-is: it is
# normalized into the CONF_VIRTUAL_TIME_OFFSET_* keys before storing).
CONF_TIME_OFFSET = "time_offset"


class ElectricityPricesViewFlowHandler(ElectricityPricesDialogLanguage, ConfigSubentryFlow):
    """
    Handle subentry flows for time-travel views.

    Creation asks for the home when the account has several, then for
    the offset mode (days vs. same date in an earlier year), then for the
    offset itself and the view's behaviour; reconfigure jumps straight to the
    latter, keeping the mode fixed so the view keeps its identity.
    """

    def __init__(self) -> None:
        """Initialize the flow."""
        super().__init__()
        self._mode: str = MODE_DAYS
        self._home_config: ElectricityPricesHomeConfig | None = None

    def _real_now(self) -> datetime:
        """Return the real now on the home's clock, once the running home has learned its timezone."""
        runtime_data: ElectricityPricesData | None = getattr(self._get_entry(), "runtime_data", None)
        now = dt_util.now()
        if runtime_data is None or self._home_config is None:
            return now
        home = runtime_data.homes.get(self._home_config.subentry_id)
        return now.astimezone(home.coordinator.time.time_zone) if home else now

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Pick the offset mode for a new time-travel view, once its home is known."""
        if self._home_config is None:
            homes = list(iter_home_configs(self._get_entry()))
            if not homes:
                return self.async_abort(reason="no_home")
            if len(homes) > 1:
                return await self.async_step_home()
            [self._home_config] = homes

        today = self._real_now().date()
        years_available = max_selectable_years(today)

        if user_input is not None:
            self._mode = user_input[CONF_VIRTUAL_TIME_OFFSET_MODE]
            return await self.async_step_offset()

        if not years_available:
            # Yearly mode needs a full year of quarter-hourly data behind it.
            # Until then it can only produce unavailable entities, so skip the
            # choice entirely rather than offering a dead end.
            self._mode = MODE_DAYS
            return await self.async_step_offset()

        return self.async_show_form(
            step_id="user",
            data_schema=probatio.Schema(
                {
                    probatio.Required(CONF_VIRTUAL_TIME_OFFSET_MODE, default=MODE_DAYS): SelectSelector(
                        SelectSelectorConfig(
                            options=[
                                SelectOptionDict(value=MODE_DAYS, label="days"),
                                SelectOptionDict(value=MODE_YEARLY, label="yearly"),
                            ],
                            mode=SelectSelectorMode.LIST,
                            translation_key="offset_mode",
                        )
                    ),
                }
            ),
        )

    async def async_step_home(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Pick the home of a new time-travel view."""
        homes = {home_config.key: home_config for home_config in iter_home_configs(self._get_entry())}
        if user_input is not None:
            self._home_config = homes.get(user_input[CONF_HOME_ID])
            return await self.async_step_user()

        return self.async_show_form(
            step_id="home",
            data_schema=get_home_schema([SelectOptionDict(value=key, label=home.title) for key, home in homes.items()]),
        )

    async def async_step_offset(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Configure the offset and behaviour of a new time-travel view."""
        parent_entry = self._get_entry()
        home_config = self._home_config
        if home_config is None:
            return self.async_abort(reason="no_home")
        errors: dict[str, str] = {}

        if user_input is not None:
            offsets = _normalize_offset(user_input, self._mode)
            errors = self._validate(offsets)

            if not errors:
                unique_id = self._build_unique_id(home_config, offsets)
                if any(subentry.unique_id == unique_id for subentry in parent_entry.subentries.values()):
                    return self.async_abort(reason="already_configured")

                data = {
                    **home_reference(home_config.home_id, home_config.key),
                    **_build_data(offsets, self._mode, user_input),
                }
                title = self._build_title(home_config, data)
                return self.async_create_entry(
                    title=title,
                    data=data,
                    description=f"Time-travel view: {title}",
                    description_placeholders={"offset": title},
                    unique_id=unique_id,
                )

        return self.async_show_form(
            step_id="offset",
            data_schema=self._offset_schema(),
            errors=errors,
            description_placeholders=self._placeholders(),
        )

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Update an existing time-travel view."""
        await async_load_translations(self.hass, self._language)
        parent_entry = self._get_entry()
        subentry = self._get_reconfigure_subentry()
        self._home_config = home_config = home_config_of_view(parent_entry, subentry)
        if home_config is None:
            return self.async_abort(reason="no_home")
        self._mode = MODE_YEARLY if subentry.data.get(CONF_VIRTUAL_TIME_OFFSET_MODE) == MODE_YEARLY else MODE_DAYS
        errors: dict[str, str] = {}

        if user_input is not None:
            offsets = _normalize_offset(user_input, self._mode)
            errors = self._validate(offsets)

            if not errors:
                unique_id = self._build_unique_id(home_config, offsets)
                clashes = any(
                    other.unique_id == unique_id and other.subentry_id != subentry.subentry_id
                    for other in parent_entry.subentries.values()
                )
                if clashes:
                    return self.async_abort(reason="already_configured")

                # Store the normalized offset, not the raw form input - the form
                # carries a duration dict that the coordinator cannot read.
                data = _build_data(offsets, self._mode, user_input)
                return self.async_update_and_abort(
                    parent_entry,
                    subentry,
                    unique_id=unique_id,
                    title=self._build_title(home_config, data),
                    data_updates=data,
                )

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self._offset_schema(subentry.data),
            errors=errors,
            description_placeholders=self._placeholders(subentry.data),
        )

    def _validate(self, offsets: _Offsets) -> dict[str, str]:
        """
        Check that the requested offset points at a usable date.

        Returns:
            Field errors, empty when the offset is fine.

        """
        shift = build_time_shift(
            {
                CONF_VIRTUAL_TIME_OFFSET_MODE: self._mode,
                CONF_VIRTUAL_TIME_OFFSET_DAYS: offsets.days,
                CONF_VIRTUAL_TIME_OFFSET_YEARS: offsets.years,
                CONF_VIRTUAL_TIME_OFFSET_HOURS: offsets.hours,
                CONF_VIRTUAL_TIME_OFFSET_MINUTES: offsets.minutes,
            }
        )

        if shift.is_live:
            return {"base": "no_time_offset"}
        if not shift.has_data_coverage(self._real_now()):
            return {"base": "before_quarter_hourly"}
        return {}

    def _offset_schema(self, current: Any = None) -> probatio.Schema:
        """Build the offset form for the active mode, pre-filled from current data."""
        data = current or {}
        today = self._real_now().date()

        if self._mode == MODE_YEARLY:
            primary = {
                probatio.Required(
                    CONF_VIRTUAL_TIME_OFFSET_YEARS,
                    default=int(data.get(CONF_VIRTUAL_TIME_OFFSET_YEARS, -1)),
                ): NumberSelector(
                    NumberSelectorConfig(
                        mode=NumberSelectorMode.SLIDER,
                        min=-max_selectable_years(today),
                        max=-1,
                        step=1,
                    )
                )
            }
        else:
            primary = {
                probatio.Required(
                    CONF_VIRTUAL_TIME_OFFSET_DAYS,
                    default=int(data.get(CONF_VIRTUAL_TIME_OFFSET_DAYS, 0)),
                ): NumberSelector(
                    NumberSelectorConfig(
                        mode=NumberSelectorMode.SLIDER,
                        # Shrinks to what there is quarter-hourly data for.
                        min=-max_selectable_days(today),
                        max=0,
                        step=1,
                    )
                )
            }

        return probatio.Schema(
            {
                **primary,
                # DurationSelector cannot express negative values, so it always
                # shows the magnitude and the sign is applied on save.
                probatio.Optional(
                    CONF_TIME_OFFSET,
                    default={
                        "hours": abs(int(data.get(CONF_VIRTUAL_TIME_OFFSET_HOURS, 0))),
                        "minutes": abs(int(data.get(CONF_VIRTUAL_TIME_OFFSET_MINUTES, 0))),
                    },
                ): DurationSelector(
                    DurationSelectorConfig(
                        allow_negative=False,
                        enable_day=False,  # Days are handled by the slider above
                    )
                ),
                probatio.Optional(
                    CONF_REALISTIC_TOMORROW,
                    default=bool(data.get(CONF_REALISTIC_TOMORROW, DEFAULT_REALISTIC_TOMORROW)),
                ): BooleanSelector(),
                probatio.Optional(
                    CONF_TOMORROW_ARRIVAL_HOUR,
                    default=int(data.get(CONF_TOMORROW_ARRIVAL_HOUR, DEFAULT_TOMORROW_ARRIVAL_HOUR)),
                ): NumberSelector(
                    NumberSelectorConfig(
                        mode=NumberSelectorMode.BOX,
                        min=0,
                        max=23,
                        step=1,
                    )
                ),
                probatio.Optional(
                    CONF_HEADLESS,
                    default=bool(data.get(CONF_HEADLESS, DEFAULT_HEADLESS)),
                ): BooleanSelector(),
            }
        )

    def _placeholders(self, current: Any = None) -> dict[str, str]:
        """Provide context for the form description, including a live preview."""
        real_now = self._real_now()
        return {
            "earliest_date": QUARTER_HOURLY_SINCE.isoformat(),
            "max_days": str(max_selectable_days(real_now.date())),
            "max_years": str(max_selectable_years(real_now.date())),
            "retention_days": str(RETENTION_WARNING_DAYS),
            "preview": self._preview(real_now, current),
        }

    def _preview(self, real_now: datetime, current: Any) -> str:
        """
        Render "real time -> shown time" for the currently stored offset.

        Shows what the view would report right now, which is far easier to sanity
        check than a slider position. Empty for a view being created, since there
        is no offset yet.
        """
        if not current:
            return ""

        shift = build_time_shift(current)
        if shift.is_live:
            return ""

        shifted = shift.resolve(real_now)
        if shifted is None:
            missing = get_translation(["common", "no_such_date"], self._language)
            return f"{real_now:%Y-%m-%d %H:%M} -> {missing}"
        return f"{real_now:%Y-%m-%d %H:%M} -> {shifted:%Y-%m-%d %H:%M}"

    def _build_unique_id(self, home_config: ElectricityPricesHomeConfig, offsets: _Offsets) -> str:
        """Build a unique ID identifying this home plus offset combination."""
        primary = f"y{offsets.years}" if self._mode == MODE_YEARLY else f"d{offsets.days}"
        return f"{home_config.key}_hist_{primary}h{offsets.hours}m{offsets.minutes}"

    def _build_title(self, home_config: ElectricityPricesHomeConfig, data: dict[str, Any]) -> str:
        """Build the view title: home name, offset description, headless marker."""
        description = self._format_offset_description(data)
        title = f"{home_config.title} ({description})"
        if data.get(CONF_HEADLESS):
            title = f"{title} [headless]"
        return title

    def _format_offset_description(self, data: dict[str, Any]) -> str:
        """
        Format the configured offset into a human-readable description.

        Examples:
            -7 days -> "7 days ago" (English) / "vor 7 Tagen" (German)
            -2 hours -> "2 hours ago" (English) / "vor 2 Stunden" (German)
            -7 days -02:30 -> "7 days - 02:30" (compact format when time is added)

        """
        time_units = self._time_units()

        years = int(data.get(CONF_VIRTUAL_TIME_OFFSET_YEARS, 0))
        days = int(data.get(CONF_VIRTUAL_TIME_OFFSET_DAYS, 0))
        hours = int(data.get(CONF_VIRTUAL_TIME_OFFSET_HOURS, 0))
        minutes = int(data.get(CONF_VIRTUAL_TIME_OFFSET_MINUTES, 0))

        is_yearly = data.get(CONF_VIRTUAL_TIME_OFFSET_MODE) == MODE_YEARLY
        primary_count = abs(years) if is_yearly else abs(days)
        primary_unit = (
            ("years" if primary_count != 1 else "year") if is_yearly else ("days" if primary_count != 1 else "day")
        )
        has_time = hours != 0 or minutes != 0

        if primary_count and has_time:
            # Compact format: "7 days - 02:30"
            primary_part = time_units[primary_unit].format(count=primary_count)
            return f"{primary_part} - {abs(hours):02d}:{abs(minutes):02d}"

        parts = []
        if primary_count:
            parts.append(time_units[primary_unit].format(count=primary_count))
        if hours:
            parts.append(time_units["hours" if abs(hours) != 1 else "hour"].format(count=abs(hours)))
        if minutes:
            parts.append(time_units["minutes" if abs(minutes) != 1 else "minute"].format(count=abs(minutes)))

        if not parts:
            return time_units.get("now", "now")

        # All offsets are negative (historical data only)
        return time_units["ago"].format(parts=" ".join(parts))

    def _time_units(self) -> dict[str, str]:
        """Return the localized time unit templates, falling back to English."""
        cached = get_custom_translation(["time_units"], self.hass.config.language)
        time_units = dict(cached) if isinstance(cached, dict) else {}

        defaults = {
            "day": "{count} day",
            "days": "{count} days",
            "hour": "{count} hour",
            "hours": "{count} hours",
            "minute": "{count} minute",
            "minutes": "{count} minutes",
            "year": "{count} year",
            "years": "{count} years",
            "ago": "{parts} ago",
            "now": "now",
        }
        for key, value in defaults.items():
            time_units.setdefault(key, value)
        return time_units


class _Offsets(NamedTuple):
    """Normalized (never positive) offset components."""

    days: int
    years: int
    hours: int
    minutes: int


def _normalize_offset(user_input: dict[str, Any], mode: str) -> _Offsets:
    """
    Normalize form input into negative offset components.

    Only historical data exists, so every component is forced negative. Seconds
    from the duration selector are ignored - the integration works on 15-minute
    intervals and minute precision is already more than enough. The component
    that does not belong to the active mode is zeroed so it cannot linger in
    storage after a mode change.
    """
    time_offset = user_input.get(CONF_TIME_OFFSET) or {}
    days = -abs(int(user_input.get(CONF_VIRTUAL_TIME_OFFSET_DAYS, 0)))
    years = -abs(int(user_input.get(CONF_VIRTUAL_TIME_OFFSET_YEARS, 0)))
    return _Offsets(
        days=0 if mode == MODE_YEARLY else days,
        years=years if mode == MODE_YEARLY else 0,
        hours=-abs(int(time_offset.get("hours", 0))),
        minutes=-abs(int(time_offset.get("minutes", 0))),
    )


def _build_data(offsets: _Offsets, mode: str, user_input: dict[str, Any]) -> dict[str, Any]:
    """Build the subentry data payload from normalized offsets and form input."""
    return {
        CONF_VIRTUAL_TIME_OFFSET_MODE: mode,
        CONF_VIRTUAL_TIME_OFFSET_DAYS: offsets.days,
        CONF_VIRTUAL_TIME_OFFSET_YEARS: offsets.years,
        CONF_VIRTUAL_TIME_OFFSET_HOURS: offsets.hours,
        CONF_VIRTUAL_TIME_OFFSET_MINUTES: offsets.minutes,
        CONF_REALISTIC_TOMORROW: bool(user_input.get(CONF_REALISTIC_TOMORROW, DEFAULT_REALISTIC_TOMORROW)),
        CONF_TOMORROW_ARRIVAL_HOUR: int(user_input.get(CONF_TOMORROW_ARRIVAL_HOUR, DEFAULT_TOMORROW_ARRIVAL_HOUR)),
        CONF_HEADLESS: bool(user_input.get(CONF_HEADLESS, DEFAULT_HEADLESS)),
    }

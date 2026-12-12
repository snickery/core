"""Tests for Glances integration."""

from unittest.mock import AsyncMock, MagicMock, patch

from freezegun.api import FrozenDateTimeFactory
from glances_api.exceptions import (
    GlancesApiAuthorizationError,
    GlancesApiConnectionError,
    GlancesApiNoDataAvailable,
)
import pytest
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed

from homeassistant.components.glances.const import (
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_TIMEOUT,
    DOMAIN,
)
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant

from . import MOCK_USER_INPUT


async def test_successful_config_entry(hass: HomeAssistant) -> None:
    """Test that Glances is configured successfully."""

    entry = MockConfigEntry(domain=DOMAIN, data=MOCK_USER_INPUT)
    entry.add_to_hass(hass)

    await hass.config_entries.async_setup(entry.entry_id)

    assert entry.state is ConfigEntryState.LOADED


@pytest.mark.parametrize(
    ("error", "entry_state"),
    [
        (GlancesApiAuthorizationError, ConfigEntryState.SETUP_ERROR),
        (GlancesApiConnectionError, ConfigEntryState.SETUP_RETRY),
        (GlancesApiNoDataAvailable, ConfigEntryState.SETUP_ERROR),
    ],
)
async def test_setup_error(
    hass: HomeAssistant,
    error: Exception,
    entry_state: ConfigEntryState,
    mock_api: MagicMock,
) -> None:
    """Test Glances failed due to api error."""

    entry = MockConfigEntry(domain=DOMAIN, data=MOCK_USER_INPUT)
    entry.add_to_hass(hass)

    mock_api.return_value.get_ha_sensor_data.side_effect = error
    await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is entry_state


@pytest.mark.parametrize(
    ("unsupported_versions", "expected_version"),
    [
        ((), 5),
        ((5,), 4),
        ((5, 4), 3),
    ],
)
async def test_api_version_fallback(
    hass: HomeAssistant,
    mock_api: MagicMock,
    unsupported_versions: tuple[int, ...],
    expected_version: int,
) -> None:
    """Test the newest Glances API version the server supports is used."""
    versions: list[int] = []

    def create_api(**kwargs):
        versions.append(kwargs["version"])
        api = MagicMock()
        api.get_ha_sensor_data = mock_api.return_value.get_ha_sensor_data
        if kwargs["version"] in unsupported_versions:
            api.get_ha_sensor_data = AsyncMock(side_effect=GlancesApiNoDataAvailable)
        return api

    mock_api.side_effect = create_api
    entry = MockConfigEntry(domain=DOMAIN, data=MOCK_USER_INPUT)
    entry.add_to_hass(hass)

    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.LOADED
    assert versions == [*unsupported_versions, expected_version]


async def test_no_supported_api_version(
    hass: HomeAssistant,
    mock_api: MagicMock,
) -> None:
    """Test setup fails when the server supports no known Glances API version."""
    mock_api.return_value.get_ha_sensor_data.side_effect = GlancesApiNoDataAvailable
    entry = MockConfigEntry(domain=DOMAIN, data=MOCK_USER_INPUT)
    entry.add_to_hass(hass)

    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert mock_api.call_count == 3


async def test_entity_unavailable_on_update_error(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    mock_api: MagicMock,
) -> None:
    """Test that entities become unavailable when a data update fails."""
    entry = MockConfigEntry(domain=DOMAIN, data=MOCK_USER_INPUT)
    entry.add_to_hass(hass)

    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert hass.states.get("sensor.0_0_0_0_ssl_disk_used").state != STATE_UNAVAILABLE

    mock_api.return_value.get_ha_sensor_data.side_effect = GlancesApiConnectionError(
        "Connection to http://localhost:61209/api/4/all failed"
    )
    freezer.tick(DEFAULT_SCAN_INTERVAL)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()

    assert hass.states.get("sensor.0_0_0_0_ssl_disk_used").state == STATE_UNAVAILABLE


async def test_dedicated_httpx_client_uses_timeout(
    hass: HomeAssistant,
) -> None:
    """The integration's dedicated httpx client uses DEFAULT_TIMEOUT."""
    entry = MockConfigEntry(domain=DOMAIN, data=MOCK_USER_INPUT)
    entry.add_to_hass(hass)

    with patch(
        "homeassistant.components.glances.create_async_httpx_client"
    ) as mock_create:
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert entry.state is ConfigEntryState.LOADED

        kwargs = mock_create.call_args.kwargs
        assert kwargs["timeout"] == DEFAULT_TIMEOUT
        assert kwargs["verify_ssl"] == MOCK_USER_INPUT["verify_ssl"]


async def test_unload_entry(hass: HomeAssistant) -> None:
    """Test removing Glances."""
    entry = MockConfigEntry(domain=DOMAIN, data=MOCK_USER_INPUT)
    entry.add_to_hass(hass)

    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.NOT_LOADED
    assert DOMAIN not in hass.data

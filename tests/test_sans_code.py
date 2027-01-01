"""Relecture du 1er janvier 2027 : ce qui peut ouvrir la maison sans le dire demande le code.

Un portail se commande souvent par un relais, un script ou une scène, et Home Assistant ne le
sait pas. Tout ce qui n'est pas reconnu sans doute possible (serrure, portail, volet roulant)
passe sous code ; « Sans code » le libère, appareil par appareil.
"""

from __future__ import annotations

import asyncio

import pytest
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import Event, HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.folonia.const import CONF_CONTROL, CONF_EXEMPT

from .fake_folonia import FakeFolonia
from .test_link import linked  # noqa: F401

pytestmark = pytest.mark.enable_socket


async def _share(hass, entry, entity_id, service, attributes, **options) -> list[str]:
    calls: list[str] = []

    async def record(call) -> None:
        calls.append(call.service)

    hass.services.async_register(*service.split("."), record)
    hass.states.async_set(entity_id, "off", {"friendly_name": "Portail", **attributes})
    async_expose_entity(hass, "conversation", entity_id, True)
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, CONF_CONTROL: [entity_id], **options}
    )
    await hass.async_block_till_done()
    return calls


@pytest.mark.parametrize(
    ("entity_id", "service", "attributes"),
    [
        ("lock.porte", "lock.unlock", {}),
        ("cover.portail", "cover.open_cover", {"device_class": "gate"}),
        ("cover.portail_sans_classe", "cover.open_cover", {}),
        ("switch.relais_portail", "switch.turn_on", {}),
        ("switch.relais_portail", "switch.turn_off", {}),
        ("script.ouvrir_portail", "script.turn_on", {}),
        ("scene.arrivee", "scene.turn_on", {}),
        ("input_boolean.ouvrir", "input_boolean.turn_on", {}),
    ],
)
async def test_sous_code_par_defaut(
    hass: HomeAssistant,
    linked: tuple[FakeFolonia, MockConfigEntry, list[Event]],  # noqa: F811
    entity_id: str,
    service: str,
    attributes: dict,
) -> None:
    fake, entry, _ = linked
    calls = await _share(hass, entry, entity_id, service, attributes)
    reply = await fake.request("command", entity_id=entity_id, service=service, data={})
    assert reply.get("error") == "code_required"
    assert calls == []
    reply = await fake.request(
        "command", entity_id=entity_id, service=service, data={}, code="2468"
    )
    assert reply["ok"] is True
    await hass.async_block_till_done()
    assert calls == [service.split(".")[1]]


@pytest.mark.parametrize(
    ("entity_id", "service", "attributes"),
    [
        # Un volet roulant ou un store s'ouvre sans code : c'est écrit dans les conditions.
        ("cover.volet", "cover.open_cover", {"device_class": "shutter"}),
        ("cover.store", "cover.open_cover", {"device_class": "blind"}),
        # Fermer reste libre, y compris un volet sans classe.
        ("cover.portail_sans_classe", "cover.close_cover", {}),
    ],
)
async def test_sans_code_ce_qui_ne_peut_pas_ouvrir(
    hass: HomeAssistant,
    linked: tuple[FakeFolonia, MockConfigEntry, list[Event]],  # noqa: F811
    entity_id: str,
    service: str,
    attributes: dict,
) -> None:
    fake, entry, _ = linked
    calls = await _share(hass, entry, entity_id, service, attributes)
    reply = await fake.request("command", entity_id=entity_id, service=service, data={})
    assert reply["ok"] is True
    await hass.async_block_till_done()
    assert calls == [service.split(".")[1]]


async def test_sans_code_choisi_par_la_personne(
    hass: HomeAssistant,
    linked: tuple[FakeFolonia, MockConfigEntry, list[Event]],  # noqa: F811
) -> None:
    fake, entry, _ = linked
    calls = await _share(
        hass,
        entry,
        "switch.prise_salon",
        "switch.turn_on",
        {},
        **{CONF_EXEMPT: ["switch.prise_salon"]},
    )
    reply = await fake.request(
        "command", entity_id="switch.prise_salon", service="switch.turn_on", data={}
    )
    assert reply["ok"] is True
    await hass.async_block_till_done()
    assert calls == ["turn_on"]


async def test_un_script_lent_ne_retient_pas_la_suite(
    hass: HomeAssistant,
    linked: tuple[FakeFolonia, MockConfigEntry, list[Event]],  # noqa: F811
) -> None:
    fake, entry, _ = linked
    release = asyncio.Event()

    async def slow(call) -> None:
        await release.wait()

    hass.services.async_register("script", "turn_on", slow)
    hass.states.async_set("script.long", "off", {"friendly_name": "Long"})
    async_expose_entity(hass, "conversation", "script.long", True)
    hass.config_entries.async_update_entry(
        entry,
        options={**entry.options, CONF_CONTROL: ["script.long"], CONF_EXEMPT: ["script.long"]},
    )
    await hass.async_block_till_done()
    reply = await asyncio.wait_for(
        fake.request("command", entity_id="script.long", service="script.turn_on", data={}), 4
    )
    assert reply["ok"] is True
    release.set()

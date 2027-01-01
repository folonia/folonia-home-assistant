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
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.folonia import exposure, settings
from custom_components.folonia.const import (
    CONF_CONTROL,
    CONF_EXEMPT,
    CONF_EXEMPT_KEYS,
    CONF_LOCK_HASH,
    CONF_LOCK_SALT,
    CONF_PHRASE_HASH,
    CONF_PHRASE_SALT,
)

from .fake_folonia import FakeFolonia
from .test_link import linked  # noqa: F401

pytestmark = pytest.mark.enable_socket


async def _share(hass, entry, entity_id, service, attributes, state="off", **options) -> list[str]:
    calls: list[str] = []

    async def record(call) -> None:
        calls.append(call.service)

    hass.services.async_register(*service.split("."), record)
    hass.states.async_set(entity_id, state, {"friendly_name": "Portail", **attributes})
    async_expose_entity(hass, "conversation", entity_id, True)
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, CONF_CONTROL: [entity_id], **options}
    )
    await hass.async_block_till_done()
    return calls


def _exempt(hass, *entity_ids: str) -> dict:
    """Des exemptions telles que la page les enregistre : avec l'empreinte de chaque appareil."""
    return {
        CONF_EXEMPT: list(entity_ids),
        CONF_EXEMPT_KEYS: settings.exemption_keys(hass, entity_ids),
    }


async def _exempt_now(hass, entry, *entity_ids: str) -> None:
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, **_exempt(hass, *entity_ids)}
    )
    await hass.async_block_till_done()


async def _coded(fake, calls, entity_id, service, data=None) -> None:
    """Sans code : refusé, rien n'est commandé ; avec le bon code : commandé."""
    before = len(calls)
    reply = await fake.request("command", entity_id=entity_id, service=service, data=data or {})
    assert reply.get("error") == "code_required"
    assert len(calls) == before
    reply = await fake.request(
        "command", entity_id=entity_id, service=service, data=data or {}, code="2468"
    )
    assert reply["ok"] is True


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
        ("cover.rideau", "cover.open_cover", {"device_class": "curtain"}),
        ("cover.toile", "cover.open_cover", {"device_class": "shade"}),
        ("cover.auvent", "cover.open_cover", {"device_class": "awning"}),
        ("cover.clapet", "cover.open_cover", {"device_class": "damper"}),
        # Fermer reste libre pour un portail ouvert ou qui s'ouvre, y compris sans classe.
        ("cover.portail_sans_classe", "cover.close_cover", {}),
        ("cover.portail", "cover.stop_cover", {"device_class": "gate"}),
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
    calls = await _share(hass, entry, entity_id, service, attributes, state="open")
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
    )
    await _exempt_now(hass, entry, "switch.prise_salon")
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
        entry, options={**entry.options, CONF_CONTROL: ["script.long"]}
    )
    await _exempt_now(hass, entry, "script.long")
    reply = await asyncio.wait_for(
        fake.request("command", entity_id="script.long", service="script.turn_on", data={}), 4
    )
    assert reply["ok"] is True
    release.set()


# --- Contre-vérification du 1er janvier 2027 --------------------------------------------------


@pytest.mark.parametrize(
    ("domain", "service"),
    [("light", "light.turn_on"), ("light", "light.turn_off"), ("fan", "fan.turn_on")],
)
async def test_relais_presente_comme_une_lumiere(
    hass: HomeAssistant,
    linked: tuple[FakeFolonia, MockConfigEntry, list[Event]],  # noqa: F811
    domain: str,
    service: str,
) -> None:
    """A : « Changer le type » d'un interrupteur (switch_as_x) ne le libère pas du code."""
    fake, entry, _ = linked
    entity_id = (
        er.async_get(hass)
        .async_get_or_create(domain, "switch_as_x", "relais-portail", suggested_object_id="portail")
        .entity_id
    )
    calls = await _share(hass, entry, entity_id, service, {})
    await _coded(fake, calls, entity_id, service)
    # Une vraie lumière reste libre.
    calls = await _share(hass, entry, f"{domain}.salon", service, {})
    reply = await fake.request("command", entity_id=f"{domain}.salon", service=service, data={})
    assert reply["ok"] is True


@pytest.mark.parametrize("state", ["closed", "closing", "unknown", "unavailable"])
@pytest.mark.parametrize(
    ("service", "data"),
    [
        ("cover.close_cover", {}),
        ("cover.stop_cover", {}),
        ("cover.set_cover_position", {"position": 0}),
    ],
)
@pytest.mark.parametrize("attributes", [{"device_class": "gate"}, {}])
async def test_fermer_un_portail_deja_ferme_demande_le_code(
    hass: HomeAssistant,
    linked: tuple[FakeFolonia, MockConfigEntry, list[Event]],  # noqa: F811
    state: str,
    service: str,
    data: dict,
    attributes: dict,
) -> None:
    """B : fermé, un portail à impulsion s'ouvrirait à la moindre commande."""
    fake, entry, _ = linked
    calls = await _share(hass, entry, "cover.portail", service, attributes, state=state)
    await _coded(fake, calls, "cover.portail", service, data)


@pytest.mark.parametrize("state", ["closed", "open"])
async def test_fermer_un_volet_roulant_reste_libre(
    hass: HomeAssistant,
    linked: tuple[FakeFolonia, MockConfigEntry, list[Event]],  # noqa: F811
    state: str,
) -> None:
    fake, entry, _ = linked
    await _share(
        hass, entry, "cover.volet", "cover.close_cover", {"device_class": "shutter"}, state=state
    )
    reply = await fake.request(
        "command", entity_id="cover.volet", service="cover.close_cover", data={}
    )
    assert reply["ok"] is True


@pytest.mark.parametrize("device_class", ["Gate", "portail", "", "garage", "door", "window", 3])
async def test_classe_de_volet_inconnue_sous_code(
    hass: HomeAssistant,
    linked: tuple[FakeFolonia, MockConfigEntry, list[Event]],  # noqa: F811
    device_class,
) -> None:
    """C : seuls les volets roulants, stores, rideaux, auvents et clapets sont libres."""
    fake, entry, _ = linked
    calls = await _share(
        hass, entry, "cover.portail", "cover.open_cover", {"device_class": device_class}
    )
    await _coded(fake, calls, "cover.portail", "cover.open_cover")


async def test_exemption_ne_passe_pas_a_un_autre_appareil(
    hass: HomeAssistant,
    linked: tuple[FakeFolonia, MockConfigEntry, list[Event]],  # noqa: F811
) -> None:
    """E : une prise « Sans code » supprimée, un relais de portail qui reprend son nom."""
    fake, entry, _ = linked
    registry = er.async_get(hass)
    prise = registry.async_get_or_create("switch", "demo", "prise", suggested_object_id="prise")
    calls = await _share(hass, entry, prise.entity_id, "switch.turn_on", {})
    await _exempt_now(hass, entry, prise.entity_id)
    reply = await fake.request(
        "command", entity_id=prise.entity_id, service="switch.turn_on", data={}
    )
    assert reply["ok"] is True
    registry.async_remove(prise.entity_id)
    hass.states.async_remove(prise.entity_id)
    relais = registry.async_get_or_create("switch", "demo", "relais", suggested_object_id="prise")
    assert relais.entity_id == prise.entity_id and relais.id != prise.id
    hass.states.async_set(relais.entity_id, "off", {"friendly_name": "Portail"})
    await hass.async_block_till_done()
    await _coded(fake, calls, relais.entity_id, "switch.turn_on")
    # La page ne le montre plus « Sans code » ; enregistrer le retire.
    assert settings.shared(hass, entry.options)[2] == []


async def test_exemption_tombe_si_l_appareil_change_de_classe(
    hass: HomeAssistant,
    linked: tuple[FakeFolonia, MockConfigEntry, list[Event]],  # noqa: F811
) -> None:
    fake, entry, _ = linked
    calls = await _share(
        hass, entry, "cover.fenetre", "cover.open_cover", {"device_class": "window"}
    )
    await _exempt_now(hass, entry, "cover.fenetre")
    reply = await fake.request(
        "command", entity_id="cover.fenetre", service="cover.open_cover", data={}
    )
    assert reply["ok"] is True
    hass.states.async_set(
        "cover.fenetre", "off", {"friendly_name": "Portail", "device_class": "gate"}
    )
    await _coded(fake, calls, "cover.fenetre", "cover.open_cover")


async def test_exemptions_d_avant_0_6_reprises_au_demarrage(
    hass: HomeAssistant,
    linked: tuple[FakeFolonia, MockConfigEntry, list[Event]],  # noqa: F811
) -> None:
    """Sans empreinte, une exemption ne vaut rien ; au démarrage, elle reçoit celle de son
    appareil s'il est là, et tombe sinon."""
    _, entry, _ = linked
    hass.states.async_set("binary_sensor.porte", "off", {"device_class": "door"})
    hass.states.async_set("cover.portail", "closed", {"device_class": "gate"})
    legacy = {
        **entry.options,
        CONF_EXEMPT: ["binary_sensor.porte", "cover.portail", "binary_sensor.disparue"],
    }
    legacy.pop(CONF_EXEMPT_KEYS, None)
    state = hass.states.get("binary_sensor.porte")
    assert exposure.is_exempt(hass, state, legacy) is False
    migrated = settings.migrate_exemptions(hass, legacy)
    assert migrated is not None
    # Le capteur est repris ; le portail, qui ouvre la maison, ne l'est pas (I) : il a pu prendre
    # le nom d'une fenêtre exemptée.
    assert migrated[CONF_EXEMPT] == ["binary_sensor.porte"]
    assert exposure.is_exempt(hass, state, migrated) is True
    assert settings.migrate_exemptions(hass, migrated) is None


async def test_aucun_code_regle_est_dit(
    hass: HomeAssistant,
    linked: tuple[FakeFolonia, MockConfigEntry, list[Event]],  # noqa: F811
) -> None:
    """Un foyer sans code ni mot de passe : Oscar sait dire pourquoi la prise ne répond pas."""
    fake, entry, _ = linked
    options = {
        k: v
        for k, v in entry.options.items()
        if k not in (CONF_LOCK_HASH, CONF_LOCK_SALT, CONF_PHRASE_HASH, CONF_PHRASE_SALT)
    }
    hass.config_entries.async_update_entry(entry, options=options)
    calls = await _share(hass, entry, "switch.prise", "switch.turn_on", {})
    reply = await fake.request(
        "command", entity_id="switch.prise", service="switch.turn_on", data={}, code="2468"
    )
    assert reply.get("error") == "code_not_set"
    assert calls == []


async def test_un_script_en_echec_n_est_pas_dit_lance(
    hass: HomeAssistant,
    linked: tuple[FakeFolonia, MockConfigEntry, list[Event]],  # noqa: F811
) -> None:
    """Un vrai script qui échoue aussitôt : `script.turn_on` tairait l'erreur."""
    fake, entry, _ = linked
    assert await async_setup_component(
        hass,
        "script",
        {"script": {"portail": {"sequence": [{"action": "folonia_essai.inexistant"}]}}},
    )
    await hass.async_block_till_done()
    async_expose_entity(hass, "conversation", "script.portail", True)
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, CONF_CONTROL: ["script.portail"]}
    )
    await _exempt_now(hass, entry, "script.portail")
    reply = await fake.request(
        "command", entity_id="script.portail", service="script.turn_on", data={}
    )
    assert reply.get("error") == "failed"


async def test_une_scene_en_echec_n_est_pas_dite_lancee(
    hass: HomeAssistant,
    linked: tuple[FakeFolonia, MockConfigEntry, list[Event]],  # noqa: F811
) -> None:
    fake, entry, _ = linked

    async def broken(call) -> None:
        raise HomeAssistantError("appareil injoignable")

    hass.services.async_register("scene", "turn_on", broken)
    hass.states.async_set("scene.arrivee", "2027-01-01T00:00:00", {"friendly_name": "Arrivée"})
    async_expose_entity(hass, "conversation", "scene.arrivee", True)
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, CONF_CONTROL: ["scene.arrivee"]}
    )
    await _exempt_now(hass, entry, "scene.arrivee")
    reply = await fake.request(
        "command", entity_id="scene.arrivee", service="scene.turn_on", data={}
    )
    assert reply.get("error") == "failed"


async def test_exemption_d_avant_0_6_pas_reprise_par_un_appareil_plus_recent(
    hass: HomeAssistant,
    linked: tuple[FakeFolonia, MockConfigEntry, list[Event]],  # noqa: F811
) -> None:
    """Une prise exemptée en 0.5, supprimée, puis un relais du même nom inscrit après le dernier
    enregistrement des réglages : au démarrage, son exemption n'est pas reprise."""
    _, entry, _ = linked
    registry = er.async_get(hass)
    saved = dt_util.utcnow()
    await asyncio.sleep(0.01)
    relais = registry.async_get_or_create(
        "binary_sensor", "demo", "porte", suggested_object_id="porte"
    )
    hass.states.async_set(relais.entity_id, "off", {"device_class": "door"})
    legacy = {**entry.options, CONF_EXEMPT: [relais.entity_id]}
    legacy.pop(CONF_EXEMPT_KEYS, None)
    migrated = settings.migrate_exemptions(hass, legacy, saved)
    assert migrated is not None and migrated[CONF_EXEMPT] == []
    # Inscrit avant : repris.
    migrated = settings.migrate_exemptions(hass, legacy, dt_util.utcnow())
    assert migrated is not None and migrated[CONF_EXEMPT] == [relais.entity_id]


async def test_fermer_un_portail_a_l_etat_suppose_demande_le_code(
    hass: HomeAssistant,
    linked: tuple[FakeFolonia, MockConfigEntry, list[Event]],  # noqa: F811
) -> None:
    """Un portail de modèle « optimiste » dit ouvert ce qu'il a cru ouvrir : rien ne le prouve."""
    fake, entry, _ = linked
    calls = await _share(
        hass,
        entry,
        "cover.portail",
        "cover.close_cover",
        {"device_class": "gate", "assumed_state": True},
        state="open",
    )
    await _coded(fake, calls, "cover.portail", "cover.close_cover")


async def _group(hass, entry, entity_id, members, state="open", **attributes) -> list[str]:
    calls: list[str] = []

    async def record(call) -> None:
        calls.append(call.service)

    domain = entity_id.split(".")[0]
    for service in ("turn_on", "turn_off", "open_cover", "close_cover", "stop_cover"):
        hass.services.async_register(domain, service, record)
    hass.states.async_set(
        entity_id, state, {"friendly_name": "Groupe", "entity_id": members, **attributes}
    )
    async_expose_entity(hass, "conversation", entity_id, True)
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, CONF_CONTROL: [entity_id]}
    )
    await hass.async_block_till_done()
    return calls


@pytest.mark.parametrize("service", ["cover.close_cover", "cover.stop_cover"])
async def test_groupe_de_portails_se_ferme_sous_code(
    hass: HomeAssistant,
    linked: tuple[FakeFolonia, MockConfigEntry, list[Event]],  # noqa: F811
    service: str,
) -> None:
    """F : un portail ouvert et un fermé, le groupe se dit ouvert ; « fermer » part aux deux."""
    fake, entry, _ = linked
    hass.states.async_set("cover.portail_a", "open", {"device_class": "gate"})
    hass.states.async_set("cover.portail_b", "closed", {"device_class": "gate"})
    calls = await _group(hass, entry, "cover.portails", ["cover.portail_a", "cover.portail_b"])
    await _coded(fake, calls, "cover.portails", service)


async def test_groupe_de_volets_roulants_reste_libre(
    hass: HomeAssistant,
    linked: tuple[FakeFolonia, MockConfigEntry, list[Event]],  # noqa: F811
) -> None:
    fake, entry, _ = linked
    hass.states.async_set("cover.volet_a", "closed", {"device_class": "shutter"})
    hass.states.async_set("cover.volet_b", "closed", {"device_class": "shutter"})
    await _group(
        hass,
        entry,
        "cover.volets",
        ["cover.volet_a", "cover.volet_b"],
        state="closed",
        device_class="shutter",
    )
    for service in ("cover.open_cover", "cover.close_cover"):
        reply = await fake.request("command", entity_id="cover.volets", service=service, data={})
        assert reply["ok"] is True, service


async def test_groupe_de_lumieres_avec_un_relais_sous_code(
    hass: HomeAssistant,
    linked: tuple[FakeFolonia, MockConfigEntry, list[Event]],  # noqa: F811
) -> None:
    """G : un groupe de lumières qui contient le relais du portail (présenté en lumière)."""
    fake, entry, _ = linked
    relais = er.async_get(hass).async_get_or_create(
        "light", "switch_as_x", "relais", suggested_object_id="relais"
    )
    hass.states.async_set(relais.entity_id, "off")
    hass.states.async_set("light.salon", "off")
    calls = await _group(
        hass, entry, "light.entree", [relais.entity_id, "light.salon"], state="off"
    )
    await _coded(fake, calls, "light.entree", "light.turn_on")
    # Un groupe de vraies lumières reste libre, et un groupe de groupes trop profond est un accès.
    calls = await _group(hass, entry, "light.cuisine", ["light.salon"], state="off")
    reply = await fake.request(
        "command", entity_id="light.cuisine", service="light.turn_on", data={}
    )
    assert reply["ok"] is True
    hass.states.async_set("light.g1", "off", {"entity_id": ["light.cuisine"]})
    hass.states.async_set("light.g2", "off", {"entity_id": ["light.g1"]})
    hass.states.async_set("light.g3", "off", {"entity_id": ["light.g2"]})
    assert exposure.opens_home(hass, hass.states.get("light.g3")) is True


@pytest.mark.parametrize("attributes", [{"device_class": "gate"}, {}])
async def test_liste_de_membres_vide_ne_libere_pas_un_portail(
    hass: HomeAssistant,
    linked: tuple[FakeFolonia, MockConfigEntry, list[Event]],  # noqa: F811
    attributes: dict,
) -> None:
    """J : une liste de membres vide n'est pas un groupe ; la classe compte."""
    fake, entry, _ = linked
    calls = await _group(hass, entry, "cover.portail", [], state="closed", **attributes)
    await _coded(fake, calls, "cover.portail", "cover.open_cover")


async def test_groupe_de_volets_sans_classe_se_juge_sur_sa_classe(
    hass: HomeAssistant,
    linked: tuple[FakeFolonia, MockConfigEntry, list[Event]],  # noqa: F811
) -> None:
    """Sans classe, un groupe de volets roulants est traité comme un portail seul : ouvrir
    demande le code, fermer un groupe ouvert non."""
    fake, entry, _ = linked
    hass.states.async_set("cover.volet_a", "open", {"device_class": "shutter"})
    calls = await _group(hass, entry, "cover.volets", ["cover.volet_a"], state="open")
    reply = await fake.request(
        "command", entity_id="cover.volets", service="cover.close_cover", data={}
    )
    assert reply["ok"] is True
    await _coded(fake, calls, "cover.volets", "cover.open_cover")


async def test_exemption_d_un_groupe_tombe_si_un_membre_s_ajoute(
    hass: HomeAssistant,
    linked: tuple[FakeFolonia, MockConfigEntry, list[Event]],  # noqa: F811
) -> None:
    """K : « Sans code » sur un groupe de lumières ; le relais du portail y est ajouté ensuite."""
    fake, entry, _ = linked
    hass.states.async_set("light.salon", "off")
    calls = await _group(hass, entry, "light.rez", ["light.salon"], state="off")
    hass.states.async_set("switch.relais_portail", "off")
    # Exemption d'un groupe qui ne demandait pas le code : la page ne la propose pas, la voici
    # posée à la main, puis le groupe devient un accès.
    await _exempt_now(hass, entry, "light.rez")
    hass.states.async_set(
        "light.rez",
        "off",
        {"friendly_name": "Groupe", "entity_id": ["light.salon", "switch.relais_portail"]},
    )
    await _coded(fake, calls, "light.rez", "light.turn_on")

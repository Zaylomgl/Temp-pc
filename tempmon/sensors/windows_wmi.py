"""Lecteur de capteurs Windows via WMI (zones thermiques ACPI).

Windows n'expose pas d'équivalent direct à /sys/class/hwmon, et
`psutil.sensors_temperatures()` n'est disponible que sur Linux/FreeBSD.
Le repli le plus proche sans dépendance lourde est la classe WMI standard
`MSAcpi_ThermalZoneTemperature` (namespace `root\\WMI`), qui expose les
zones thermiques ACPI de la carte mère en dixièmes de Kelvin.

Limites connues : selon le fabricant, seule une poignée de zones (voire
aucune) sont exposées ou mises à jour par le firmware, et l'accès requiert
généralement des droits administrateur. Sur ces machines, tempmon retombe
alors sur la source simulée.
"""

from __future__ import annotations

from ..config import thresholds_for
from ..model import Reading, SensorGroup, Snapshot
from .base import SensorProvider

try:  # import paresseux : wmi/pywin32 ne sont utiles que sur Windows.
    import wmi  # type: ignore
except Exception:  # pragma: no cover - dépend de l'environnement
    wmi = None


def _kelvin_tenths_to_celsius(value: float) -> float:
    return (value / 10.0) - 273.15


def _classify(name: str) -> str:
    lower = name.lower()
    if "cpu" in lower:
        return "cpu"
    if "gpu" in lower:
        return "gpu"
    return "board"


class WindowsWmiProvider(SensorProvider):
    name = "windows_wmi"

    def _lire_zones(self) -> list[tuple[str | None, float]]:
        """Interroge WMI depuis le fil courant : [(nom, dixièmes de Kelvin)].

        Un objet COM ne doit pas passer d'un fil à l'autre, et le serveur web
        lit les capteurs dans un fil différent à chaque requête : on initialise
        COM, on se connecte puis on libère à chaque lecture. Voir
        http://timgolden.me.uk/python/wmi/tutorial.html (CoInitialize).
        """
        try:  # fourni par pywin32, présent partout où wmi fonctionne.
            import pythoncom  # type: ignore
        except ImportError:  # pragma: no cover - dépend de l'environnement
            pythoncom = None

        if pythoncom:
            pythoncom.CoInitialize()
        try:
            conn = wmi.WMI(namespace="root\\WMI")
            zones = [
                (getattr(zone, "InstanceName", None), zone.CurrentTemperature)
                for zone in conn.MSAcpi_ThermalZoneTemperature()
            ]
            del conn  # libérer l'objet COM avant CoUninitialize
            return zones
        finally:
            if pythoncom:
                pythoncom.CoUninitialize()

    def available(self) -> bool:
        if wmi is None:
            return False
        try:
            return bool(self._lire_zones())
        except Exception:
            return False

    def read(self) -> Snapshot:
        groups: list[SensorGroup] = []
        kind = "board"
        default_warn, default_crit = thresholds_for(kind)
        readings: list[Reading] = []
        for i, (instance, dixiemes) in enumerate(self._lire_zones()):
            label = instance or f"TZ{i}"
            celsius = _kelvin_tenths_to_celsius(dixiemes)
            readings.append(
                Reading(
                    label=label,
                    celsius=celsius,
                    warning=default_warn,
                    critical=default_crit,
                )
            )
        if readings:
            groups.append(SensorGroup(name="ACPI", kind=kind, readings=readings))
        return Snapshot(groups=groups, source=self.name)

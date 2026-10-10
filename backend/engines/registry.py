from backend.engines.base import ComponentEngine
from backend.engines.capacitor.engine import CapacitorEngine
from backend.engines.diode.engine import DiodeEngine
from backend.engines.mosfet.engine import MosfetEngine
from backend.engines.resistor.engine import ResistorEngine

ENGINE_REGISTRY: dict[str, ComponentEngine] = {
    "mosfet": MosfetEngine(),
    "resistor": ResistorEngine(),
    "diode": DiodeEngine(),
    "capacitor": CapacitorEngine(),
}

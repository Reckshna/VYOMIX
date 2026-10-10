from abc import ABC, abstractmethod

from backend.models.screening import ComponentRecord, ModuleAResult, ModuleBResult


class EngineNotConfigured(RuntimeError):
    pass


class ComponentEngine(ABC):
    component_type: str

    def run_screening(
        self,
        component: ComponentRecord,
    ) -> tuple[ModuleAResult, ModuleBResult]:
        return self.run_module_a(component), self.run_module_b(component)

    @abstractmethod
    def run_module_a(self, component: ComponentRecord) -> ModuleAResult:
        raise NotImplementedError

    @abstractmethod
    def run_module_b(self, component: ComponentRecord) -> ModuleBResult:
        raise NotImplementedError

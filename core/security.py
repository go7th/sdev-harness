"""Identities are issued by trusted adapters, never taken from model parameters."""
from dataclasses import dataclass
from core.store import Fault

@dataclass(frozen=True)
class Principal:
    id: str
    role: str
    permissions: frozenset[str]
    scope: frozenset[str] = frozenset({'*'})

    def require(self, permission, resource=None):
        if permission not in self.permissions or (resource and '*' not in self.scope and resource not in self.scope):
            raise Fault('permission denied: '+permission,403)

    def human(self):
        if self.role != 'human': raise Fault('protected human session required',403)

HUMAN = Principal('local-operator','human',frozenset({'manage','inspect','retrieve','task','execute','approve','business.read','draft.create','draft.retract'}))
MACHINE = Principal('model-tool','machine',frozenset({'inspect','retrieve','task','execute','business.read','draft.create','draft.retract'}))

"""
Planning of flexible loads at the lowest cost.
"""
from .planning import Slot, Need, NodePlan, Plan, buildSlots, trimSlots, selectSlots, makePlan
from .forecast import HistoryProfile

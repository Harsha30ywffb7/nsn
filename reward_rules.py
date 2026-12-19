"""Owner-editable reward options. Monetary amounts use paise."""
import re
from decimal import Decimal
from dataclasses import dataclass

LEGACY='Separate welcome stamps (current style)'
FIRST='One card: bonus on first-ever purchase'
EACH='One card: bonus on first purchase of each card'
MODES=(LEGACY,FIRST,EACH)
DEFAULT={'reward_layout':LEGACY,'reward_first':'2','reward_gift_cap':'200000'}
@dataclass(frozen=True)
class Plan:
    visits:int
    extra:int
    cap:int
    unified:bool
    @property
    def slots(self):return self.visits+self.extra
    def filled(self,visits):return visits+self.extra if visits else 0
def rule_config(layout,goal,first,cap,first_customer=True):
    if layout not in MODES or type(goal)!=int or not 1<=goal<=24 or type(first)!=int or not 1<=first<=goal or cap<=0:
        raise ValueError('Choose a valid reward plan and a first-bill stamp count no higher than the card total.')
    unified=layout!=LEGACY
    extra=first-1 if layout==EACH or layout==FIRST and first_customer else 0
    return Plan(goal-extra,extra,cap,unified)
def rupees(s):
    s=s.strip()
    if not re.fullmatch(r'[0-9]{1,7}(?:\.[0-9]{1,2})?',s):
        raise ValueError('Enter an amount such as 2000 or 2000.50.')
    return int(Decimal(s)*100)
def margin(plan,net,cost,gift,other):
    sales=plan.visits*net
    return sales,sales-plan.visits*cost-gift-other

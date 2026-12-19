"""Windows counter -> hosted Rewards. Never sends bill lines, amounts, names, or phone digits."""
import json, re
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener
import reward_design as design
import store as st
from hosted_rewards import identity
from public_rewards import hostname

KEY=re.compile(r'[a-f0-9]{64}')
PATH=re.compile(r'/bill/[a-f0-9]{32}')
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None

class Client:
    def __init__(self,base,key):
        self.base='https://'+hostname(base,False)
        if not KEY.fullmatch(key):raise st.Problem('Enter the private Rewards connection key (64 lowercase hex characters).')
        self.key=key
    def call(self,path,data):
        req=Request(self.base+path,data=json.dumps(data,separators=(',',':')).encode(),headers={
            'Authorization':'Bearer '+self.key,'Content-Type':'application/json','Cache-Control':'no-store','User-Agent':'NSN-Textiles-Rewards-Counter/1.2'})
        with_error=False
        try:
            with build_opener(NoRedirect()).open(req,timeout=4) as response:
                result=json.loads(response.read(18*1024*1024 if path=="/counter/device/latest" else 65536))
        except HTTPError as e:
            try:result=json.loads(e.read(4096))
            except (ValueError,OSError):result={}
            with_error=True
        except (OSError,ValueError):raise st.Problem('Hosted Rewards could not be reached. The bill remains saved locally.')
        if with_error or not isinstance(result,dict):
            raise st.Problem('Hosted Rewards did not accept this operation. Check the connection and receipt status.')
        return result
    def publish(self,cfg,*,test):
        status=self.call('/counter/health',{})
        if status.get('service')!='nsn-hosted-rewards' or status.get('v')!=1:raise st.Problem('The HTTPS link is not a compatible NSN Rewards server.')
        if status.get('mode') != ('test' if test else 'shop'):
            raise st.Problem('Use a separate test deployment for fictional bills and a shop deployment for real Rewards.')
        keys=(*design.DEFAULT,'brand','logo','reward_goal','reward_welcome','reward_layout','reward_first','reward_gift_cap')
        if self.call('/counter/config',{k:cfg[k] for k in keys}).get('saved') is not True:
            raise st.Problem('Hosted Rewards settings were not confirmed.')
    def optins(self,after,feed):
        return self.call('/counter/whatsapp-consents',{'after':after,'feed_id':feed})
    def active_optin(self,phone):
        return self.call('/counter/whatsapp-consent-status',{'member':self.member(phone)}).get('allowed') is True
    def claims(self,after,feed_id):
        return self.call('/counter/claims',{'after':after,'feed_id':feed_id})
    def sale_key(self,ref):
        return identity(self.key,'receipt',str(ref))
    def member(self,phone):
        return identity(self.key,'member',st.phone(phone))
    def identifiers(self,phone,ref):
        return {'sale_key':self.sale_key(ref), 'member':self.member(phone)}
    def issue(self,phone,ref):
        path=self.call('/counter/issue',self.identifiers(phone,ref)).get('path','')
        if not isinstance(path,str) or not PATH.fullmatch(path):
            raise st.Problem('Hosted Rewards did not confirm the receipt QR.')
        return self.base+path
    def void(self,phone,ref):
        return self.call('/counter/void',self.identifiers(phone,ref)).get('status')
    def status(self,phone):
        return self.call('/counter/member',{'member':self.member(phone)})
    def redeem(self,phone,cycle,amount):
        return self.call('/counter/redeem',{'member':self.member(phone),'cycle':cycle,'amount':amount}).get('redeemed') is True

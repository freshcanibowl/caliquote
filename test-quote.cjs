// Offline deterministic checks. No external services or secrets.
const assert = require('node:assert/strict');
const vm = require('node:vm');
const html = require('node:fs').readFileSync('index.html','utf8');
const elements = {};
const get = id => elements[id] ||= {value:'',classList:{add(){},remove(){},toggle(){}},addEventListener(){}};
let summary;
const ctx = {document:{documentElement:{},getElementById:get,querySelector:get,querySelectorAll:()=>[]},
  localStorage:{getItem(){},setItem(){}},navigator:{clipboard:{writeText(s){summary=s}}},setTimeout(){}};
vm.runInNewContext(html.split('<script>').pop().split('</script>')[0],ctx);
async function run(){
 for (const lang of ['en','ms','zh']) {
  ctx.setLang(lang);
  const quote=async(text,total)=>{
    get('orderInput').value=text;
    await ctx.processOrder();
    assert.equal(get('totalAmount').textContent,total,text);
  };
  await quote('tmr before 7am: 5kg cili padi merah, 2 papan telur gred A, 3 ekor siakap, sama 10kg bawang besar india','RM 188.00');
  assert.match(get('deliveryNote').textContent,/before 7am/);
  await quote('8kg cili, 2 siakap, add 20kg kentang + 5 maggi, deliver 9am','—');
  assert.match(get('review').textContent,/kentang.*maggi/);
  assert.match(get('deliveryNote').textContent,/9am/);
  assert.equal(get('confirmBtn').disabled,true);
  summary=null; ctx.copyWhatsAppSummary(); assert.equal(summary,null);
  await quote('3kg siakap, deliver 9am','RM 54.00');
  ctx.copyWhatsAppSummary(); assert.match(summary,/9am/);
  await quote('3 ekor siakap','RM 45.90');
  await quote('3公斤金目鲈','RM 54.00');
  await quote('2kg ayam','RM 21.00');
  await quote('2kg telur','—');
  await quote('20kg kentang','—');
  await quote('1.5 ekor siakap','—');
  await quote('4kg cili padi, 2 ekor siakap','RM 88.60');
  console.log(lang,'10 scenarios passed');
 }
}
run().catch(e=>{console.error(e);process.exitCode=1});

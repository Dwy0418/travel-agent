"""Local actual-spending UI; the exported travel journal stays reference-only."""
from datetime import date
import uuid

from . import expenses


def render(result):
    import streamlit as st
    if not result.get('release_checked') or result.get('example') or result.get('draft'):return
    st.markdown('#### 我的实际消费')
    st.caption('仅此版本的本机私人记录。你填写的是实际人民币支出，不会改写参考预算、行程或公开手册；不读取账户、不支付。无需填写卡号、付款凭据或订单号。')
    try:q=expenses.read(result)
    except expenses.ExpenseError as e:st.caption(str(e));return
    key='actual-expense-'+expenses._key(result)[:24]
    st.caption(f"版本 {q['edition']} · 未自动合并其他修订版的支出")
    a,b=st.columns(2);a.metric('已记录实付',f"¥{q['recorded_total']:,.2f}");b.metric('规划参考总额',f"¥{q['reference_total']:,.2f}")
    if q['budget_cap']:
        remaining=q['unrecorded_cap'];st.caption(f"总预算上限 ¥{q['budget_cap']:,.2f} · 上限减已记录支出 ¥{remaining:,.2f}。未记录消费不在其中，不代表实际余额。")
        if remaining<0:st.warning('已记录实际支出超过你的预算上限。原规划保持不变。')
    with st.form(key+'-form',clear_on_submit=True):
        label=st.text_input('消费用途',max_chars=60,placeholder='例如 午餐、油费',key=key+'-label')
        c1,c2=st.columns(2)
        category=c1.selectbox('消费分类',expenses.CATEGORIES,key=key+'-category')
        amount=c2.number_input('实际人民币金额',min_value=0.0,max_value=1_000_000.0,step=0.01,format='%.2f',key=key+'-amount')
        actual_day=st.date_input('消费日期',value=date.today(),min_value=date(2000,1,1),max_value=date(2100,12,31),key=key+'-date')
        submit=st.form_submit_button('记入实际消费',use_container_width=True)
    if submit:
        try:expenses.add(result,record_id=uuid.uuid4().hex,label=label,amount=str(amount),day=actual_day.isoformat(),category=category)
        except expenses.ExpenseError as e:st.warning(str(e))
        else:st.rerun()
    if not q['entries']:
        st.caption('尚未自行记录消费，不等于尚未付款。');return
    with st.expander(f"已记录 {len(q['entries'])} 笔实际消费",expanded=True):
        for row in q['entries']:
            c1,c2,c3=st.columns([4,2,2]);c1.write(row['label']);c1.caption(row['date']+' · '+row['category']);c2.write(f"¥{row['amount']:,.2f}")
            if c3.button('移除',key=key+'-remove-'+row['id']):st.session_state[key+'-pending']=row['id']
            if st.session_state.get(key+'-pending')==row['id']:
                st.warning('仅删除这笔自行录入的记录，不退款、不改行程。')
                yes,no=st.columns(2)
                if yes.button('确认移除',key=key+'-confirm-'+row['id']):
                    try:expenses.delete(result,row['id'],confirm=True)
                    except expenses.ExpenseError as e:st.warning(str(e))
                    else:st.session_state.pop(key+'-pending',None);st.rerun()
                if no.button('保留',key=key+'-cancel-'+row['id']):st.session_state.pop(key+'-pending',None);st.rerun()

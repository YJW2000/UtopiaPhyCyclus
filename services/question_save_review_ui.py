"""Review the exact questions about to be written by the classic workbench."""
import hashlib
import json

import streamlit as st

from services.question_type_service import infer_question_type
from utils.latex_ops import parse_meta_data


def approve_question_save(key, questions, *, warnings=(), context=()):
    rows = []
    fingerprint = hashlib.sha256()
    for question in questions:
        meta, _ = parse_meta_data(question.content)
        rows.append(dict(年份=question.year, 试卷类别=question.paper_type, 试卷名称=question.paper,
                         原卷题号=question.number, 知识板块=question.subject,
                         题型=meta.get('题型') or infer_question_type(question.content, question.subject),
                         标签=meta.get('标签', '')))
        fingerprint.update(hashlib.sha256(question.content.encode()).digest())
    fingerprint.update(json.dumps([rows, warnings, context], ensure_ascii=False).encode())
    stamp = fingerprint.hexdigest()
    if st.session_state.pop(key + '_approved', None) == stamp:
        st.session_state.pop(key + '_review', None)
        return True
    st.session_state[key + '_review'] = dict(rows=rows, warnings=warnings, stamp=stamp)
    return False


def render_save_review(key, *, on_confirm=None, disabled=False):
    review = st.session_state.get(key + '_review')
    if not review:
        return False
    st.markdown('#### 核对题目信息')
    st.table(review['rows'])
    for warning in review['warnings']:
        st.warning(warning)
    confirm, cancel = st.columns(2)

    def approve():
        st.session_state[key + '_approved'] = review['stamp']
        if on_confirm:
            try:
                on_confirm()
            finally:
                st.session_state.pop(key + '_approved', None)

    confirmed = confirm.button('确认保存', key=key + '_confirm', type='primary', disabled=disabled, on_click=approve)
    cancel.button('取消', key=key + '_cancel', on_click=st.session_state.pop, args=(key + '_review', None))
    if not confirmed:
        st.session_state.pop(key + '_approved', None)
    return confirmed

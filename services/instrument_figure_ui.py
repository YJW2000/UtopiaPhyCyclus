"""Web and desktop controls for a question's original and editable instrument figures."""
import os

from utils.instrument_figures import get_project_mode, list_figures, set_figure_kind, set_figure_mode, set_project_mode


def desktop_handlers(library, workspace):
    def settings(params):
        if "mode" in params:
            set_project_mode(library, params["mode"])
        return {"mode": get_project_mode(library)}

    def items(params):
        document = workspace._read(params["id"])
        return list_figures(params["source"], project_dir=library, source_dir=workspace._directory(document["id"]))

    def select(params):
        if "kind" in params:
            return {"source": set_figure_kind(params["source"], params["figure"], params["kind"])}
        return {"source": set_figure_mode(params["source"], params["figure"], params["mode"])}

    def measurement(params, verify=False):
        from services.instrument_comparison import compare_figure, verify_figure
        document = workspace._read(params.get("id"))
        source_dir = workspace._directory(document["id"])
        def run(job):
            job.progress("正在比对仪器原图与重绘图")
            args = (params["source"], params["figure"], library)
            options = dict(source_dir=source_dir, roi=params.get("roi"))
            if verify:
                result = {"source": verify_figure(*args, **options,
                                                  semantics_confirmed=params.get("confirmed") is True)}
            else:
                result = compare_figure(*args, **options)
            job.publish(lambda: result)
        return workspace.jobs.submit(run, document["id"])

    return {"figures.settings": settings, "figures.list": items, "figures.select": select,
            "figures.compare": measurement, "figures.verify": lambda p: measurement(p, True)}


def web_project_settings(project):
    import streamlit as st
    library = os.getenv("UTOPIA_DESKTOP_LIBRARY") or project
    modes = ("auto", "original", "tikz")
    labels = dict(auto="自动（线稿用重绘，实物用原图）", original="原图", tikz="重绘图")
    current = get_project_mode(library)
    st.radio("仪器图默认版本", modes, index=modes.index(current), key="instrument_project_mode",
             horizontal=True, format_func=labels.get,
             on_change=lambda: set_project_mode(library, st.session_state["instrument_project_mode"]))


def web_figure_controls(source_key, key_prefix, on_change=None, source_dir=None):
    import streamlit as st
    source = st.session_state.get(source_key, "")
    if "%<utopia-instrument " not in source:
        return
    modes = ("inherit", "original", "tikz")
    labels = dict(inherit="跟随项目", original="原图", tikz="重绘图")
    from pathlib import Path
    project = os.getenv("UTOPIA_DESKTOP_LIBRARY") or Path(__file__).resolve().parents[1]
    for index, item in enumerate(list_figures(source, project_dir=project, source_dir=source_dir), 1):
        key = f"{key_prefix}-instrument-{item['id']}"
        def update(figure_id=item["id"], widget=key):
            st.session_state[source_key] = set_figure_mode(st.session_state[source_key], figure_id,
                                                         st.session_state[widget])
            if on_change:
                on_change()
        # Keep the widget in step with manual TeX edits or a restored question.
        st.session_state[key] = item["mode"]
        st.radio(f"仪器图 {index}", modes, horizontal=True, key=key, on_change=update,
                 format_func=labels.get)
        if item["status"] != "verified":
            st.caption("已保存重绘，像素待核验。" if item.get("tikz") else "此图只有原图。")
        if item.get("tikz"):
            with st.expander(f"对照并验收仪器图 {index}"):
                _web_compare(source_key, key, item, on_change, source_dir)


def _web_compare(source_key, key, item, on_change, source_dir):
    import hashlib
    import streamlit as st
    from pathlib import Path
    from services.instrument_comparison import compare_figure, verify_figure
    source = st.session_state[source_key]
    project = os.getenv("UTOPIA_DESKTOP_LIBRARY") or Path(__file__).resolve().parents[1]
    kinds = {"diagram": "可复刻线稿", "photo": "实物图", "unreproducible": "无法可靠复刻"}
    kind_key = key + "-kind"
    def classify():
        st.session_state[source_key] = set_figure_kind(st.session_state[source_key], item["id"], st.session_state[kind_key])
        if on_change:
            on_change()
    st.selectbox("题图类型", tuple(kinds), index=list(kinds).index(item["kind"]) if item.get("kind") in kinds else 1,
                 format_func=kinds.get, key=kind_key, on_change=classify)
    text = st.text_area("关键局部像素框（每行一组 左,上,右,下）", height=72, key=key + "-roi")
    try:
        roi = [[int(v.strip()) for v in line.replace("，", ",").split(",")]
               for line in text.splitlines() if line.strip()] or None
        if roi is not None and any(len(box) != 4 for box in roi):
            raise ValueError
    except ValueError:
        st.error("请输入四个整数。")
        return
    stamp = hashlib.sha256((source + str(roi)).encode()).hexdigest()
    result_key = key + "-comparison"
    if st.button("生成原图、重绘图与叠图", key=key + "-compare"):
        try:
            result = compare_figure(source, item["id"], project, source_dir=source_dir, roi=roi)
            st.session_state[result_key] = (stamp, result)
        except (ValueError, OSError, RuntimeError) as exc:
            st.error(str(exc))
    cached = st.session_state.get(result_key)
    if cached and cached[0] == stamp:
        result = cached[1]
        st.caption(result["message"])
        for col, field, title in zip(st.columns(3), ("originalPreview", "candidatePreview", "overlayPreview"),
                                     ("原图", "重绘图", "叠图")):
            if result.get(field):
                import base64
                col.image(base64.b64decode(result[field].split(",", 1)[-1]), caption=title)
        if result.get("passed"):
            confirmed = st.checkbox("已核对刻度、读数、端子、标注及选项差异", key=key + stamp + "-semantics")
            if st.button("核准这幅重绘图", disabled=not confirmed, key=key + "-verify"):
                try:
                    st.session_state[source_key] = verify_figure(source, item["id"], project,
                        source_dir=source_dir, roi=roi, semantics_confirmed=confirmed)
                    if on_change:
                        on_change()
                    st.rerun()
                except (ValueError, OSError, RuntimeError) as exc:
                    st.error(str(exc))

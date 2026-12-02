"""Parse marked dialogue while keeping the original lines available for captions."""

import json
import re

ROLE = re.compile(r"^(?:[-*]\s+)?(?:\*\*)?([^:：\n]{1,70})[：:](?:\*\*)?\s*(.*)$")
FIELD = re.compile(r"(?:^|[。\n；;])\s*(主角|配角|外觀|聲線(?:識別)?|音色|性別)\s*[：:]\s*")
GENDER_MARK = re.compile(r"\s*[（(](男|女|中性|male|female|neutral)[）)]\s*$", re.IGNORECASE)
STAGE = re.compile(r"^(?:（[^）]*）|\([^)]*\)|【[^】]*】|\[[^\]]*\])\s*$")
OVERLAP = re.compile(r"^[（(\[【]同時[）)\]】]\s*")
GENDERS = {"男": "male", "女": "female", "中性": "neutral",
           "male": "male", "female": "female", "neutral": "neutral"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def gender(value):
    return GENDERS.get(str(value).strip().casefold())


def role_identity(label):
    label = label.removeprefix("**").removesuffix("**").strip()
    match = GENDER_MARK.search(label)
    return (label[:match.start()].strip(), gender(match[1])) if match else (label, None)


def character_profile(source):
    if source.lstrip().startswith("{"):
        data = json.loads(source)
        main = data.get("protagonist")
        require(isinstance(main, dict), "角色聖經須指定一位主角。")
        others = data.get("supporting", [])
        require(isinstance(others, list) and all(isinstance(item, dict) for item in others),
                "配角資料須為角色清單。")
        roles = {}
        for item in [main, *others]:
            name = item.get("name")
            require(isinstance(name, str) and name.strip() and name.strip() not in roles,
                    "角色名稱缺少或重複。")
            roles[name.strip()] = {**item, "name": name.strip()}
            if identity := gender(item.get("gender")):
                roles[name.strip()]["gender"] = identity
        return main["name"].strip(), roles

    normalized = "\n".join(
        re.sub(r"^(?:\s*[-*]\s+|\s*#{1,6}\s+)", "", line)
        .replace("**", "").strip()
        for line in source.splitlines()
    )
    fields = list(FIELD.finditer(normalized))
    roles, protagonist, current = {}, None, None
    for index, match in enumerate(fields):
        end = fields[index + 1].start() if index + 1 < len(fields) else len(normalized)
        value = normalized[match.end():end].strip(" \t\n。；;")
        key = match[1]
        if key == "主角":
            require(not protagonist and value, "角色聖經須指定一位主角。")
            protagonist, identity = role_identity(value)
            current = roles.setdefault(protagonist, {"name": protagonist})
            if identity:
                current["gender"] = identity
        elif key == "配角":
            current = None
            for item in re.split(r"[。；;\n]+", value):
                if not item.strip():
                    continue
                name, identity = role_identity(item)
                pair = re.split(r"[,，、]", name, maxsplit=1)
                if len(pair) == 2:
                    name, identity = pair[0].strip(), identity or gender(pair[1])
                require(name and name not in roles, "角色名稱缺少或重複。")
                current = roles[name] = {"name": name}
                if identity:
                    current["gender"] = identity
        elif current is not None and value:
            if key == "外觀":
                current["appearance"] = value
            elif key == "性別":
                current["gender"] = gender(value)
            elif key == "聲線識別":
                current["voice_id"] = value
            else:
                current["voice"] = value
    return protagonist, roles


def parse_dialogue(inputs, parameters):
    protagonist, roles = character_profile(inputs["character_bible"])
    require(protagonist in roles, "角色聖經須指定一位主角。")
    main = roles[protagonist]
    require(main.get("voice_id") or main.get("voice"), f"缺少主角 {protagonist} 的指定聲線。")
    require(main.get("appearance"), f"缺少主角 {protagonist} 的外觀設定。")

    lines, cues = [], []
    title = None
    for source in inputs["script"].splitlines():
        raw = source.strip()
        if not raw or raw.startswith("#"):
            continue
        if STAGE.fullmatch(raw):
            cues.append({"before_line": len(lines) + 1, "text": raw})
            continue
        match = ROLE.fullmatch(raw)
        require(match is not None, f"台詞未標明角色：{raw[:45]}")
        name, identity = role_identity(match[1])
        text = match[2].strip()
        if name in {"標題", "片名", "Title"}:
            require(title is None and text, "標題缺少或重複。")
            title = text
            continue
        if name in {"動作", "場景", "舞台指示"}:
            cues.append({"before_line": len(lines) + 1, "text": text})
            continue
        require(name and text, "有缺少角色或內容的台詞。")
        profile = roles.setdefault(name, {"name": name})
        if identity:
            require(not profile.get("gender") or profile["gender"] == identity,
                    f"配角 {name} 的性別標註互相衝突。")
            profile["gender"] = identity
        supporting = name != protagonist
        require(not supporting or gender(profile.get("gender")), f"缺少配角 {name} 的性別。")
        overlap = OVERLAP.match(text)
        if overlap:
            text = text[overlap.end():].strip()
            require(lines and text, "同時說話標記需要前一句及實際台詞。")
        lines.append({"line_id": f"line_{len(lines) + 1}", "speaker": name,
                      "role": "supporting" if supporting else "protagonist",
                      "text": text, "overlap_with_previous": overlap is not None})

    require(any(line["role"] == "protagonist" for line in lines), "腳本缺少主角台詞。")
    plan = {"title": title or re.split(r"[。！？!?]", lines[0]["text"], maxsplit=1)[0][:24],
            "protagonist": protagonist, "roles": roles, "lines": lines, "stage_cues": cues}
    return {"dialogue_plan": plan,
            "has_supporting_dialogue": any(line["role"] == "supporting" for line in lines)}


def empty_supporting_tracks(inputs, parameters):
    return {"supporting_tracks": []}

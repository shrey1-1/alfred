# Copied from slug (https://github.com/slug-discord/slug), MIT License, Copyright (c) 2026 slug.

from typing import Dict, Any, Optional, List
import discord
from discord import ui


def serialize_view(view: Optional[discord.ui.View]) -> Optional[Dict[str, Any]]:
    if not view:
        return None

    children_data = []
    if hasattr(view, "children"):
        for child in view.children:
            children_data.append(serialize_component(child))

    return {"type": view.__class__.__name__, "children": children_data}


def serialize_component(component: Any) -> Optional[Dict[str, Any]]:
    if component is None:
        return None

    type_mapping = {
        "ScriptButton": "button",
        "Button": "button",
        "ScriptSelect": "select",
        "Select": "select",
        "TextDisplay": "text",
        "Separator": "separator",
        "Section": "section",
        "Container": "container",
        "Thumbnail": "thumbnail",
        "MediaGallery": "gallery",
    }

    class_name = component.__class__.__name__
    comp_type = type_mapping.get(class_name, class_name.lower())

    data = {"type": comp_type}

    if hasattr(component, "to_component_dict"):
        try:
            payload = component.to_component_dict()
            data.update(payload)
            data["type"] = comp_type
        except:
            pass
    elif hasattr(component, "to_dict"):
        try:
            payload = component.to_dict()
            data.update(payload)
            data["type"] = comp_type
        except:
            pass

    if hasattr(component, "children"):
        data["children"] = [serialize_component(c) for c in component.children]
        data["components"] = data["children"]

    if hasattr(component, "accent_colour") and component.accent_colour:
        data["accent_colour"] = str(component.accent_colour)

    if hasattr(component, "content"):
        data["content"] = component.content

    if hasattr(component, "text"):
        data["text"] = serialize_component(getattr(component, "text", None))
    if hasattr(component, "accessory"):
        data["accessory"] = serialize_component(getattr(component, "accessory", None))

    if hasattr(component, "media"):
        media = component.media
        if hasattr(media, "url"):
            data["url"] = media.url

    if hasattr(component, "items"):
        data["items"] = [serialize_component(i) for i in component.items]

    if comp_type == "button" and "style" in data and isinstance(data["style"], int):
        style_map = {1: "primary", 2: "secondary", 3: "success", 4: "danger", 5: "link"}
        data["style"] = style_map.get(data["style"], "secondary")

    if "emoji" in data and isinstance(data["emoji"], dict):
        eid = data["emoji"].get("id")
        if eid is not None:
            data["emoji"]["id"] = str(eid)

    if comp_type == "container" and "children" in data:
        new_children = []
        for child in data["children"]:
            c_type = child.get("type")

            if c_type == "section":
                section_children = child.get("children") or child.get("components") or []
                for sc in section_children:
                    if sc.get("type") == "text":
                        raw_title = sc.get("content", "")
                        if raw_title.startswith("### **"):
                            raw_title = raw_title.replace("### **", "").replace("**", "")
                        data["title"] = raw_title.strip()
                        break

                acc = child.get("accessory")
                if acc and isinstance(acc, dict):
                    data["thumbnail"] = acc.get("url")

            elif c_type == "actionrow":
                if "children" in child:
                    new_children.extend(child["children"])
                elif "components" in child:
                    new_children.extend(child["components"])
                elif "items" in child:
                    new_children.extend(child["items"])

            elif c_type == "text" and child.get("content", "").startswith("### **"):
                raw_title = child["content"]
                raw_title = raw_title.replace("### **", "").replace("**", "")
                data["title"] = raw_title.strip()

            else:
                new_children.append(child)

        data["children"] = new_children
        data["components"] = new_children

    return data

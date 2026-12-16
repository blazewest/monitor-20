/** @odoo-module **/
import { Component, useProps, t } from "@odoo/owl";
import { registry } from "@web/core/registry";

export class CopyToClipboardField extends Component {
    static template = "check_erro.CopyToClipboardField";

    props = useProps({
        record: t.object(),
        name: t.string(),
        // các prop tuỳ chọn khác của field nếu cần:
        id: t.string().optional(),
        readonly: t.boolean().optional(),
        options: t.object().optional(),
    });

    get value() {
        return this.props.record?.data?.[this.props.name] || "";
    }

    async onCopy() {
        const text = this.value;
        if (!text) return;
        try {
            if (navigator.clipboard && window.isSecureContext) {
                await navigator.clipboard.writeText(text);
            } else {
                const ta = document.createElement("textarea");
                ta.value = text;
                ta.style.position = "fixed";
                ta.style.opacity = "0";
                document.body.appendChild(ta);
                ta.select();
                document.execCommand("copy");
                document.body.removeChild(ta);
            }
            this.env.services.notification.add("Đã copy vào clipboard!", { type: "success" });
        } catch (e) {
            this.env.services.notification.add("Copy thất bại: " + e.message, { type: "danger" });
        }
    }
}

registry.category("fields").add("copy_to_clipboard", {
    component: CopyToClipboardField,
    supportedTypes: ["char"],
});
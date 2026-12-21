package org.operations.inbox;

import android.content.ComponentName;
import android.content.Intent;
import android.content.pm.ActivityInfo;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.content.pm.ResolveInfo;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;
import java.util.HashSet;
import java.util.Set;
import java.util.function.BooleanSupplier;
import java.util.function.Consumer;

/** A system chooser may dispatch immediately when only one handler exists.
 * Resolve without text, require an explicit selection and check it again before sending. */
final class TrialTransfer {
    private final LinearLayout panel;
    private final PackageManager packages;
    private final BooleanSupplier live;
    private final Consumer<ComponentName> transfer;

    TrialTransfer(LinearLayout parent, BooleanSupplier live, Consumer<ComponentName> transfer) {
        panel = new LinearLayout(parent.getContext());
        panel.setOrientation(LinearLayout.VERTICAL);
        parent.addView(panel);
        packages = panel.getContext().getPackageManager();
        this.live = live;
        this.transfer = transfer;
    }

    void clear() {
        panel.removeAllViews();
    }

    private void button(String text, Runnable action) {
        Button button = new Button(panel.getContext());
        button.setFilterTouchesWhenObscured(true);
        button.setSaveEnabled(false);
        button.setAllCaps(false);
        button.setText(text);
        button.setOnClickListener(v -> {
            if (live.getAsBoolean() && v.getParent() == panel) action.run();
        });
        panel.addView(button);
    }

    private void explain(String text) {
        TextView notice = new TextView(panel.getContext());
        notice.setTextSize(16);
        notice.setText(text);
        notice.setSaveEnabled(false);
        panel.addView(notice);
    }

    void offer() {
        clear();
        button("已核对全文，选择应用", this::choose);
    }

    private static Intent request() {
        return new Intent(Intent.ACTION_SEND).setType("text/plain");
    }

    private String installation(ComponentName component) {
        try {
            PackageInfo pkg = packages.getPackageInfo(component.getPackageName(), 0);
            if (pkg.applicationInfo == null) return null;
            return pkg.applicationInfo.uid + ":" + pkg.firstInstallTime + ":" + pkg.lastUpdateTime + ":" + pkg.getLongVersionCode();
        } catch (PackageManager.NameNotFoundException gone) {
            return null;
        }
    }

    private void choose() {
        clear();
        explain("请选择可接收文字的可信应用。请核对包名和登录账号。");
        Set<ComponentName> seen = new HashSet<>();
        for (ResolveInfo target : packages.queryIntentActivities(request(), PackageManager.MATCH_DEFAULT_ONLY)) {
            ActivityInfo info = target.activityInfo;
            if (info == null || !info.exported || info.permission != null || info.packageName.equals(panel.getContext().getPackageName())
                    || info.packageName.equals("com.android.bluetooth")) continue;
            ComponentName component = new ComponentName(info.packageName, info.name);
            String installed = installation(component);
            if (installed == null || !seen.add(component)) continue;
            String label = target.loadLabel(packages).toString().replaceAll("[\\p{Cc}\\p{Cf}\\p{Zl}\\p{Zp}]", "");
            if (label.length() > 40) label = label.substring(0, 40);
            button(label + " · " + info.packageName, () -> confirm(component, installed));
        }
        if (seen.isEmpty()) explain("没有找到可接收文字的应用。");
        button("返回核对样稿", this::offer);
    }

    private void confirm(ComponentName component, String installed) {
        clear();
        explain("所选应用将获得标题和正文，可能保存、转发或直接发送。请确认允许交出全文，发布结果需在平台核对。");
        explain(component.flattenToShortString());
        button("重新选择", this::choose);
        button("确认将全文交给该应用", () -> {
            if (!installed.equals(installation(component))) {
                clear();
                explain("目标应用已变化，未交接。请重新核对。");
                return;
            }
            transfer.accept(component);
        });
    }
}

package org.operations.lessonlab;

import android.app.Activity;
import android.app.KeyguardManager;
import android.graphics.Color;
import android.os.Bundle;
import android.os.SystemClock;
import android.view.View;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

public final class LessonActivity extends Activity {
    static LessonActivity current;
    final Lesson lesson = new Lesson();
    private TextView header, sample, status;
    private LinearLayout actions;

    private TextView label(int size) {
        TextView view = new TextView(this);
        view.setTextSize(size);
        view.setTextColor(Color.rgb(23, 48, 59));
        view.setPadding(12, 14, 12, 14);
        actions.addView(view);
        return view;
    }

    private void row(String[] names, Runnable... handlers) {
        LinearLayout line = new LinearLayout(this);
        for (int i = 0; i < names.length; i++) {
            Button button = new Button(this);
            button.setText(names[i]);
            button.setTextSize(14);
            final Runnable handler = handlers[i];
            button.setOnClickListener(v -> {
                if (!ready()) return;
                handler.run();
                refresh();
            });
            line.addView(button, new LinearLayout.LayoutParams(0, -2, 1));
        }
        actions.addView(line);
    }

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        ScrollView scroll = new ScrollView(this);
        scroll.setFitsSystemWindows(true);
        scroll.setBackgroundColor(Color.rgb(243, 248, 246));
        actions = new LinearLayout(this);
        actions.setOrientation(LinearLayout.VERTICAL);
        actions.setPadding(32, 52, 32, 64);
        scroll.addView(actions);
        setContentView(scroll);
        label(26).setText("营运教学场");
        header = label(15);
        row(new String[]{"切换演示账号", "停止并清空"}, () -> {
            lesson.reset();
            lesson.account = lesson.account.equals("alpha") ? "beta" : "alpha";
        }, lesson::reset);
        label(17).setText("1   选择一组练习素材");
        row(Lesson.TOPICS, () -> lesson.select(0), () -> lesson.select(1), () -> lesson.select(2));
        label(17).setText("2   手动搜索，可选填入草稿");
        row(new String[]{"搜索", "填标题", "填摘要"}, lesson::search, () -> lesson.fill(false), () -> lesson.fill(true));
        sample = label(16);
        row(new String[]{"向电脑展示这次示范"}, () -> lesson.share(SystemClock.elapsedRealtime()));
        label(17).setText("3   换新素材后，允许电脑试跑一次");
        row(new String[]{"只搜索", "搜索并填标题", "搜索并填摘要"},
            () -> arm("search"), () -> arm("title"), () -> arm("summary"));
        status = label(16);
        label(17).setText("4   可选 · 离线练习板");
        row(new String[]{"允许存卡一次或展示原回执"},
            () -> lesson.prepare(getPreferences(MODE_PRIVATE), SystemClock.elapsedRealtime()));
        label(14).setText("只处理内置样例，不联网。先填草稿再允许存卡，90 秒后或失焦时关闭共享。每个演示账号每组素材只能存一次，回执保存在本机，选回原素材可再展示。");
        refresh();
    }

    private void arm(String mode) { lesson.arm(mode, SystemClock.elapsedRealtime()); }

    boolean ready() {
        return current == this && hasWindowFocus() && !isFinishing()
            && !getSystemService(KeyguardManager.class).isDeviceLocked();
    }

    private final Runnable expire = () -> {
        if (lesson.snapshot(SystemClock.elapsedRealtime()).equals("closed")) {
            lesson.reset();
            refresh();
        }
    };

    void refresh() {
        int index = lesson.choice;
        header.setText("演示账号" + (lesson.account.equals("alpha") ? "甲" : "乙") + "   ·   " + Lesson.TOPICS[index]
            + "   ·   手机已存 " + getPreferences(MODE_PRIVATE).getAll().size() + " 张");
        sample.setText((lesson.result.equals("none") ? "尚未搜索" : "搜索结果   " + Lesson.TITLES[index] + "  /  " + Lesson.SUMMARIES[index])
            + "\n本地草稿   " + (lesson.text().isEmpty() ? "空" : lesson.text()));
        status.removeCallbacks(expire);
        switch (lesson.phase) {
            case "sample": status.setText("正在展示示范，请在电脑上采样"); break;
            case "armed": status.setText("等待电脑试跑一次"); break;
            case "receipt": status.setText("试跑完成，已停在本地，请在电脑核对"); break;
            case "ready": status.setText("允许电脑将当前练习卡保存一次"); break;
            case "saved": status.setText("已存入手机练习板，正在展示原回执"); break;
            default: status.setText("未共享 · 请选择素材并搜索"); return;
        }
        status.postDelayed(expire, 90100);
    }

    @Override protected void onResume() {
        super.onResume();
        current = this;
    }

    @Override protected void onPause() {
        if (current == this) current = null;
        lesson.reset();
        refresh();
        super.onPause();
    }

    @Override public void onWindowFocusChanged(boolean focused) {
        super.onWindowFocusChanged(focused);
        if (!focused && status != null) {
            lesson.reset();
            refresh();
        }
    }
}

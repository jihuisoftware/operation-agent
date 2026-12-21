package org.operations.inbox;

import android.app.Activity;
import android.app.KeyguardManager;
import android.content.ActivityNotFoundException;
import android.content.ComponentName;
import android.content.Intent;
import android.graphics.Color;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.ParcelFileDescriptor;
import android.os.SystemClock;
import android.system.Os;
import android.system.OsConstants;
import android.system.StructPollfd;
import android.view.MotionEvent;
import android.view.View;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import java.io.FileNotFoundException;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.Arrays;
import java.util.Locale;
import java.util.UUID;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;

/** One user-opened, in-memory preview. Only the random ticket and receipt leave this screen. */
public final class DraftActivity extends Activity {
    private static final int MAX = 24576;
    private static final Handler main = new Handler(Looper.getMainLooper());
    private static DraftActivity current;
    private String ticket;
    private String receipt;
    private boolean reading;
    private long deadline;
    private Button arm, armTrial, armReply;
    private TrialTransfer share;
    private String channel;
    private DraftMark mark;
    private TextView status, title, body;
    private final Runnable expire = () -> clear("时间已到，稿件已清空。");

    private TextView label(LinearLayout panel, int size, String text) {
        TextView view = new TextView(this);
        view.setTextColor(Color.rgb(23, 48, 59));
        view.setTextSize(size);
        view.setPadding(8, 14, 8, 14);
        view.setSaveEnabled(false);
        view.setText(text);
        panel.addView(view);
        return view;
    }

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        ScrollView scroll = new ScrollView(this);
        scroll.setFitsSystemWindows(true);
        scroll.setBackgroundColor(Color.rgb(243, 248, 246));
        LinearLayout panel = new LinearLayout(this);
        panel.setOrientation(LinearLayout.VERTICAL);
        panel.setPadding(32, 50, 32, 48);
        panel.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS);
        scroll.addView(panel);
        setContentView(scroll);
        label(panel, 23, "稿件文字预览");
        label(panel, 15, "仅允许可信电脑传入一篇标题和正文。普通稿只能预览。仅人工试运营样稿可由你选择分享。切到后台或失焦即清空。");
        arm = new Button(this);
        arm.setFilterTouchesWhenObscured(true);
        arm.setText("允许接收一次 · 90 秒");
        arm.setOnClickListener(v -> begin("draft"));
        panel.addView(arm);
        armTrial = new Button(this);
        armTrial.setFilterTouchesWhenObscured(true);
        armTrial.setText("接收人工试运营样稿 · 90 秒");
        armTrial.setOnClickListener(v -> begin("trial"));
        panel.addView(armTrial);
        armReply = new Button(this);
        armReply.setFilterTouchesWhenObscured(true);
        armReply.setText("仅预览评论回复 · 90 秒");
        armReply.setOnClickListener(v -> begin("reply"));
        panel.addView(armReply);
        Button exit = new Button(this);
        exit.setText("停止并清空");
        exit.setFilterTouchesWhenObscured(true);
        exit.setOnClickListener(v -> { clear("已清空"); finish(); });
        panel.addView(exit);
        status = label(panel, 15, "尚未开放接收");
        mark = new DraftMark(panel, scroll, status, () -> live() && "draft".equals(channel) && receipt != null);
        title = label(panel, 22, "");
        body = label(panel, 18, "");
        share = new TrialTransfer(panel, () -> live() && "trial".equals(channel) && receipt != null, this::sendTrial);
        title.setFilterTouchesWhenObscured(true);
        body.setFilterTouchesWhenObscured(true);
        title.setOnClickListener(v -> mark.select(0));
        body.setOnTouchListener((v, event) -> {
            if (event.getActionMasked() == MotionEvent.ACTION_UP && receipt != null) {
                int offset = body.getOffsetForPosition(event.getX(), event.getY());
                if (offset >= 0) mark.selectLine(body.getText().toString(), offset);
            }
            return false;
        });
        body.setClickable(true);
    }

    private boolean ready() {
        return current == this && !isFinishing() && hasWindowFocus()
            && !getSystemService(KeyguardManager.class).isDeviceLocked();
    }

    private void sendTrial(ComponentName recipient) {
        if (!live() || !"trial".equals(channel) || receipt == null) return;
        Intent text = new Intent(Intent.ACTION_SEND).setType("text/plain").setComponent(recipient)
            .putExtra(Intent.EXTRA_TEXT, title.getText().toString() + "\n" + body.getText());
        clear("已清空。请在目标应用核对结果，交接不代表发布成功。");
        try {
            startActivity(text);
        } catch (ActivityNotFoundException | SecurityException unavailable) {
            status.setText("无法打开指定应用，请在电脑核对此次交接。");
        }
    }

    private void begin(String mode) {
        if (!ready() || ticket != null) return;
        channel = mode;
        ticket = UUID.randomUUID().toString();
        deadline = SystemClock.elapsedRealtime() + 90000;
        arm.setVisibility(View.GONE);
        armTrial.setVisibility(View.GONE);
        armReply.setVisibility(View.GONE);
        if ("reply".equals(mode)) status.setText("仅接收一条已审核的公开评论回复，请到电脑核对。不会发送。");
        else status.setText("trial".equals(mode) ? "仅接收人工试运营样稿，请到电脑核对。" : "请到电脑选择稿件并确认。仅本次有效。");
        main.postDelayed(expire, 90000);
    }

    private boolean live() {
        return ready() && ticket != null && SystemClock.elapsedRealtime() < deadline;
    }

    static String snapshot() {
        DraftActivity owner = current;
        if (owner == null || !owner.live()) return "closed";
        String state = owner.receipt != null ? owner.receipt : owner.reading ? "reading" : "ready";
        return owner.channel + "1." + owner.ticket + "." + state;
    }

    static String feedback() {
        DraftActivity owner = current;
        if (owner == null || !owner.live() || owner.receipt == null || owner.mark.shared() == null) return "closed";
        return "mark1." + owner.ticket + "." + owner.receipt + "." + owner.mark.shared();
    }

    static ParcelFileDescriptor accept(String nonce, String channel) throws FileNotFoundException {
        String prefix = channel + "1." + nonce + ".";
        FutureTask<Boolean> claim = new FutureTask<>(() -> {
            if (!snapshot().equals(prefix + "ready")) return false;
            current.reading = true;
            current.status.setText("正在核对本次稿件…");
            return true;
        });
        main.post(claim);
        try {
            if (claim.get(2, TimeUnit.SECONDS)) {
                ParcelFileDescriptor[] pipe = ParcelFileDescriptor.createPipe();
                new Thread(() -> receive(pipe[0], nonce, prefix), "draft-preview").start();
                return pipe[1];
            }
        } catch (Exception failed) {
            claim.cancel(false);
        }
        throw new FileNotFoundException("预览已关闭或本次接收已使用");
    }

    private static void receive(ParcelFileDescriptor pipe, String nonce, String prefix) {
        byte[] bytes = new byte[MAX + 66];
        long end = SystemClock.elapsedRealtime() + 5000;
        try (ParcelFileDescriptor.AutoCloseInputStream input = new ParcelFileDescriptor.AutoCloseInputStream(pipe)) {
            StructPollfd fd = new StructPollfd();
            fd.fd = input.getFD();
            fd.events = (short) OsConstants.POLLIN;
            int size = 0;
            while (size < bytes.length) {
                int left = (int) (end - SystemClock.elapsedRealtime());
                if (left <= 0 || Os.poll(new StructPollfd[]{fd}, left) <= 0) throw new IOException();
                int n = input.read(bytes, size, bytes.length - size);
                if (n < 0) break;
                size += n;
            }
            if (size <= 65 || size == bytes.length || bytes[64] != '\n') throw new IOException();
            MessageDigest sha = MessageDigest.getInstance("SHA-256");
            sha.update(bytes, 65, size - 65);
            StringBuilder hex = new StringBuilder();
            for (byte b : sha.digest()) hex.append(String.format(Locale.ROOT, "%02x", b & 255));
            if (!hex.toString().equals(new String(bytes, 0, 64, StandardCharsets.US_ASCII))) throw new IOException();
            String text = StandardCharsets.UTF_8.newDecoder().decode(ByteBuffer.wrap(bytes, 65, size - 65)).toString();
            int split = text.indexOf('\n');
            if (split < 1 || split > 200 || text.substring(0, split).trim().isEmpty()
                    || text.substring(split + 1).trim().isEmpty()
                    || text.matches("(?s).*[\\x00-\\x08\\x0b-\\x1f\\x7f\\u202a-\\u202e\\u2066-\\u2069].*")) {
                throw new IOException();
            }
            main.post(() -> {
                if (!snapshot().equals(prefix + "reading")) return;
                DraftActivity owner = current;
                owner.title.setText(text.substring(0, split));
                owner.body.setText(text.substring(split + 1));
                owner.receipt = hex.toString();
                if ("reply".equals(owner.channel)) {
                    owner.status.setText("已审核回复 · 仅预览，未发送。请核对账号与原评论。离开或 90 秒后清空。");
                } else if ("trial".equals(owner.channel)) {
                    owner.status.setText("人工试运营样稿 · 90 秒后清空。请先核对全文，再决定是否分享。");
                    owner.share.offer();
                } else {
                    owner.status.setText("已显示 · 90 秒后清空。轻点标题或正文中的一行，可标记一条修改建议。");
                }
                owner.deadline = SystemClock.elapsedRealtime() + 90000;
                main.removeCallbacks(owner.expire);
                main.postDelayed(owner.expire, 90000);
            });
        } catch (Exception invalid) {
            main.post(() -> {
                if (current != null && nonce.equals(current.ticket)) current.clear("未能核对完整稿件，已清空。");
            });
        } finally {
            Arrays.fill(bytes, (byte) 0);
        }
    }

    private void clear(String message) {
        main.removeCallbacks(expire);
        ticket = null;
        receipt = null;
        mark.clear();
        channel = null;
        share.clear();
        reading = false;
        title.setText("");
        body.setText("");
        status.setText(message);
        arm.setVisibility(View.VISIBLE);
        armTrial.setVisibility(View.VISIBLE);
        armReply.setVisibility(View.VISIBLE);
    }

    @Override protected void onResume() {
        super.onResume();
        current = this;
    }

    @Override protected void onPause() {
        if (current == this) current = null;
        clear("已停止接收并清空稿件。");
        super.onPause();
    }

    @Override public void onWindowFocusChanged(boolean focused) {
        super.onWindowFocusChanged(focused);
        if (!focused && ticket != null) clear("已停止接收并清空稿件。");
    }
}

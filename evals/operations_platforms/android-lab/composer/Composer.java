package org.operations.composer;

import android.app.Activity;
import android.content.Intent;
import android.os.Bundle;
import android.view.WindowManager;
import android.widget.TextView;

/** Inert test-only destination. Never display or store arbitrary shares. */
public final class Composer extends Activity {
    @Override protected void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        Intent input = getIntent();
        boolean exact = Intent.ACTION_SEND.equals(input.getAction()) && "text/plain".equals(input.getType())
            && "街角书店\n周日见面。".equals(input.getStringExtra(Intent.EXTRA_TEXT))
            && !input.hasExtra(Intent.EXTRA_STREAM) && input.getData() == null;
        TextView result = new TextView(this);
        result.setText(exact ? "离线样稿标题正文完全匹配" : "拒收未知样稿");
        result.setSaveEnabled(false);
        setContentView(result);
        setIntent(new Intent());
    }
}

package io.github.toddliusm.personal_desk

import android.view.WindowManager
import com.journeyapps.barcodescanner.ScanContract
import com.journeyapps.barcodescanner.ScanOptions
import io.flutter.embedding.android.FlutterFragmentActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel

class MainActivity : FlutterFragmentActivity() {
    private var pending: MethodChannel.Result? = null
    private val scanner = registerForActivityResult(ScanContract()) { result ->
        pending?.success(result.contents)
        pending = null
    }

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "personaldesk/device")
            .setMethodCallHandler { call, result ->
                when (call.method) {
                    "storage" -> result.success(noBackupFilesDir.absolutePath)
                    "private" -> {
                        if (call.arguments == true) window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
                        else window.clearFlags(WindowManager.LayoutParams.FLAG_SECURE)
                        result.success(null)
                    }
                    "scan" -> {
                        if (pending != null) {
                            result.error("busy", "请完成上一次扫码", null)
                        } else {
                            try {
                                pending = result
                                scanner.launch(ScanOptions().setDesiredBarcodeFormats(ScanOptions.QR_CODE)
                                    .setPrompt("扫描自己电脑上的工作台配对码")
                                    .setBeepEnabled(false).setOrientationLocked(false))
                            } catch (e: Exception) {
                                pending = null
                                result.error("camera", "无法打开相机，请改用粘贴", null)
                            }
                        }
                    }
                    else -> result.notImplemented()
                }
            }
    }
}

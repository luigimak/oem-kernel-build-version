package io.github.oemkbv.ui

import android.content.ClipData
import android.content.Intent
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.Share
import androidx.compose.material.icons.filled.Star
import androidx.compose.material.icons.outlined.Star
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.ClipEntry
import androidx.compose.ui.platform.LocalClipboard
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalLocale
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.unit.dp
import io.github.oemkbv.R
import io.github.oemkbv.data.DeviceId
import io.github.oemkbv.data.Firmware
import kotlinx.coroutines.launch

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun DetailScreen(row: Firmware?, favorite: Boolean, onBack: () -> Unit, onToggleFavorite: (DeviceId) -> Unit, modifier: Modifier = Modifier) {
  val snackbar = remember { SnackbarHostState() }
  val scope = rememberCoroutineScope()
  val clipboard = LocalClipboard.current
  val context = LocalContext.current
  val copied = stringResource(R.string.copied)
  val name = row?.deviceId?.label.orEmpty()

  fun copy(label: String, text: String) {
    scope.launch {
      clipboard.setClipEntry(ClipEntry(ClipData.newPlainText(label, text)))
      snackbar.showSnackbar(copied)
    }
  }

  Scaffold(
    modifier = modifier,
    snackbarHost = { SnackbarHost(snackbar) },
    topBar = {
      TopAppBar(
        title = { Text(name) },
        navigationIcon = { IconButton(onClick = onBack) { Icon(Icons.AutoMirrored.Filled.ArrowBack, stringResource(R.string.back)) } },
        actions = {
          if (row != null) {
            val label = stringResource(if (favorite) R.string.favorite_remove else R.string.favorite_add, row.deviceId.label)
            IconButton(onClick = { onToggleFavorite(row.deviceId) }, modifier = Modifier.testTag("favorite")) {
              Icon(if (favorite) Icons.Default.Star else Icons.Outlined.Star, label)
            }
          }
        },
      )
    },
  ) { padding ->
    if (row == null) {
      Column(Modifier.padding(padding).fillMaxSize().padding(24.dp), verticalArrangement = Arrangement.Center, horizontalAlignment = Alignment.CenterHorizontally) {
        Text(stringResource(R.string.firmware_not_found))
      }
      return@Scaffold
    }
    SelectionContainer {
      Column(
        Modifier.padding(padding).fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
      ) {
        Field(R.string.field_brand, row.brand.label)
        Field(R.string.field_device, row.device)
        Field(R.string.field_model, row.model)
        Field(R.string.field_region, row.region)
        Field(R.string.field_android, row.android)
        Field(R.string.field_firmware, row.version)
        Field(R.string.field_kernel, row.kernel, mono = true)
        Field(R.string.field_build, row.build, mono = true)
        Field(R.string.field_ota_version, row.otaVersion)
        Field(R.string.field_ota_built, row.otaBuilt)
        Field(R.string.field_linux_version, row.linuxVersion, mono = true)
        Field(R.string.field_compiler, row.compiler, mono = true)
        Field(R.string.field_source, row.source)
        Field(R.string.field_size, if (row.size > 0) stringResource(R.string.size_gib, String.format(LocalLocale.current.platformLocale, "%.2f", row.size / GIB)) else "")
        Field(R.string.field_md5, row.md5, mono = true)
        Field(R.string.field_error, row.error, mono = true, error = true)

        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
          // the kernel release (`6.6.30-android15-8-g1d2c3b4a5f6e`) and the build (`#1 SMP PREEMPT Wed Dec 10 04:46:02 UTC 2025`)
          if (row.kernel.isNotEmpty()) {
            OutlinedButton(onClick = { copy("Kernel version", row.kernel) }, modifier = Modifier.testTag("copy-kernel")) {
              Text(stringResource(R.string.copy_kernel_version))
            }
          }
          if (row.build.isNotEmpty()) {
            OutlinedButton(onClick = { copy("Build version", row.build) }, modifier = Modifier.testTag("copy-build")) {
              Text(stringResource(R.string.copy_build_version))
            }
          }
          OutlinedButton(onClick = { share(context, row) }, modifier = Modifier.testTag("share")) {
            Icon(Icons.Default.Share, null, Modifier.padding(end = 8.dp))
            Text(stringResource(R.string.share))
          }
        }
      }
    }
  }
}

private const val GIB = 1024.0 * 1024 * 1024

@Composable
private fun Field(label: Int, value: String, mono: Boolean = false, error: Boolean = false) {
  if (value.isEmpty()) return
  Column {
    Text(stringResource(label), style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
    Text(
      value,
      style = MaterialTheme.typography.bodyMedium,
      fontFamily = if (mono) FontFamily.Monospace else null,
      color = if (error) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurface,
    )
  }
}

/**
 * `OnePlus 13 EU (CPH2653) CPH2653_16.0.9.401(EX01)`, then the kernel version (`kernel_release`) and the build, one per line,
 * each when the firmware has it. The same two values the copy buttons copy.
 */
internal fun shareText(row: Firmware): String = buildString {
  append(row.deviceId.label).append(" (").append(row.model).append(") ").append(row.version)
  if (row.kernel.isNotEmpty()) append('\n').append(row.kernel)
  if (row.build.isNotEmpty()) append('\n').append(row.build)
}

private fun share(context: android.content.Context, row: Firmware) {
  val send = Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT, shareText(row))
  context.startActivity(Intent.createChooser(send, null).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
}

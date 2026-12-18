#include <cmath>
#include <QFileDialog>
#include <QFileInfo>
#include <QDockWidget>
#include <QMainWindow>
#include <QTimer>
#include <QJsonArray>
#include <QJsonDocument>
#include <QVBoxLayout>
#include <QWebChannel>
#include <QWebEngineDownloadItem>
#include <QWebEngineProfile>
#include <QWebEngineView>
#include <ament_index_cpp/get_package_share_directory.hpp>
#include <nav_msgs/msg/path.hpp>
#include <pluginlib/class_list_macros.hpp>
#include <rclcpp/rclcpp.hpp>
#include <rviz_common/panel.hpp>

namespace m1 {
class PathPublisher : public QObject {
  Q_OBJECT
public:
  explicit PathPublisher(QObject *parent) : QObject(parent) {
    node_ = std::make_shared<rclcpp::Node>("m1_waypoint_studio");
    pub_ = node_->create_publisher<nav_msgs::msg::Path>("/m1/preview/waypoints", 1);
  }
  Q_INVOKABLE QString publishPath(const QString &json) {
    const auto points = QJsonDocument::fromJson(json.toUtf8()).array();
    if (points.size() != 120) return "경로 점 수 오류";
    nav_msgs::msg::Path path;
    path.header.frame_id = "robot_base";
    path.header.stamp = node_->now();
    for (const auto &value : points) {
      const auto xyz = value.toArray();
      if (xyz.size()!=3) return "좌표 형식 오류";
      for (const auto &v : xyz) if (!v.isDouble() || !std::isfinite(v.toDouble())) return "좌표값 오류";
      geometry_msgs::msg::PoseStamped pose;
      pose.header = path.header;
      pose.pose.position.x = xyz[0].toDouble()/1000;
      pose.pose.position.y = xyz[1].toDouble()/1000;
      pose.pose.position.z = xyz[2].toDouble()/1000;
      pose.pose.orientation.w = 1;
      path.poses.push_back(pose);
    }
    pub_->publish(path);
    return "시뮬레이션 경로 발행 · /m1/preview/waypoints";
  }
private:
  rclcpp::Node::SharedPtr node_;
  rclcpp::Publisher<nav_msgs::msg::Path>::SharedPtr pub_;
};

class Studio : public rviz_common::Panel {
  Q_OBJECT
public:
  explicit Studio(QWidget *parent = nullptr) : Panel(parent) {
    auto *layout = new QVBoxLayout(this);
    layout->setContentsMargins(0, 0, 0, 0);
    auto *view = new QWebEngineView(this);
    layout->addWidget(view);
    auto *channel = new QWebChannel(view);
    channel->registerObject("ros", new PathPublisher(channel));
    view->page()->setWebChannel(channel);
    connect(view->page()->profile(), &QWebEngineProfile::downloadRequested, this,
      [this,view](QWebEngineDownloadItem *item) {
        if (item->page() != view->page()) return;
        auto path = QFileDialog::getSaveFileName(this, "CSV 저장", item->suggestedFileName());
        if (!path.isEmpty()) {
          QFileInfo file(path);
          item->setDownloadDirectory(file.absolutePath());
          item->setDownloadFileName(file.fileName());
          item->accept();
        }
      });
    auto dir = ament_index_cpp::get_package_share_directory("m1_waypoint_studio");
    view->load(QUrl::fromLocalFile(QString::fromStdString(dir + "/web/index.html")));
  }

protected:
  void showEvent(QShowEvent *event) override {
    Panel::showEvent(event);
    if (sized_) return;
    sized_ = true;
    QTimer::singleShot(0, this, [this]() {
      auto *main = qobject_cast<QMainWindow *>(window());
      auto *parent = parentWidget();
      while (parent && !qobject_cast<QDockWidget *>(parent)) parent = parent->parentWidget();
      auto *dock = qobject_cast<QDockWidget *>(parent);
      if (main && dock && !dock->isFloating() && dock->width() < 400)
        main->resizeDocks({dock}, {main->width() * 4 / 5}, Qt::Horizontal);
    });
  }

private:
  bool sized_ = false;
};
}
PLUGINLIB_EXPORT_CLASS(m1::Studio, rviz_common::Panel)
#include "panel.moc"

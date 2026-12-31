extends CanvasLayer

@onready var pause_label: Label = $PauseLabel


func _ready() -> void:
	pause_label.text = "Running"


func _process(_delta: float) -> void:
	if Input.is_action_just_pressed("pause"):
		get_tree().paused = not get_tree().paused
		pause_label.text = "Paused" if get_tree().paused else "Running"
